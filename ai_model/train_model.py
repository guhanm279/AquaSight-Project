"""Train the final MobileNetV2 flood classifier (TensorFlow/Keras). Use Google Colab if your laptop is slow.

    python ai_model/train_model.py --data dataset

Fixes versus v1
  * Scaling is done ONCE, inside the model (Rescaling -> [-1, 1]); v1 multiplied by 255 on top of 0-255 pixels
    during training but not during prediction, so the model was trained on the wrong input scale.
  * Flood is explicitly class 1, so the sigmoid output is P(Flood). v1 trained Flood = 0 but read the output
    as P(Flood), inverting every prediction.
  * A real file-level stratified 70/15/15 split (v1 used batch take/skip on a reshuffling dataset, which can leak).
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402

import config  # noqa: E402
from ai_model._data import check_size, collect, report_metrics, split_70_15_15  # noqa: E402

IMG_SIZE = (224, 224)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(config.DATASET_DIR))
    ap.add_argument("--epochs", type=int, default=15)
    ap.add_argument("--finetune-epochs", type=int, default=8)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args(argv)

    import tensorflow as tf
    from tensorflow import keras
    from tensorflow.keras import layers

    tf.keras.utils.set_random_seed(args.seed)
    paths, labels = collect(args.data)
    check_size(labels, 20)
    (p_tr, y_tr), (p_va, y_va), (p_te, y_te) = split_70_15_15(paths, labels, args.seed)
    print(f"Split 70/15/15 -> train {len(p_tr)}, validation {len(p_va)}, test {len(p_te)}")

    def load(path, y):
        img = tf.io.decode_image(tf.io.read_file(path), channels=3, expand_animations=False)
        img.set_shape([None, None, 3])
        return tf.image.resize(img, IMG_SIZE), tf.cast(y, tf.float32)  # pixels stay 0-255

    def make_ds(p, y, training):
        ds = tf.data.Dataset.from_tensor_slices((p, y))
        if training:
            ds = ds.shuffle(len(p), seed=args.seed, reshuffle_each_iteration=True)
        ds = ds.map(load, num_parallel_calls=tf.data.AUTOTUNE).batch(args.batch)
        return ds.prefetch(tf.data.AUTOTUNE)

    train_ds, val_ds, test_ds = make_ds(p_tr, y_tr, True), make_ds(p_va, y_va, False), make_ds(p_te, y_te, False)

    augment = keras.Sequential([
        layers.RandomFlip("horizontal"),          # no vertical flip: unnatural for road scenes
        layers.RandomRotation(0.06),
        layers.RandomZoom(0.15),
        layers.RandomTranslation(0.1, 0.1),
        layers.RandomBrightness(0.25, value_range=(0, 255)),
        layers.GaussianNoise(4.0),
    ], name="augment")

    base = keras.applications.MobileNetV2(input_shape=IMG_SIZE + (3,), include_top=False, weights="imagenet")
    base.trainable = False
    inputs = keras.Input(shape=IMG_SIZE + (3,))
    x = augment(inputs)                                     # active only while training
    x = layers.Rescaling(1.0 / 127.5, offset=-1.0)(x)       # == mobilenet_v2.preprocess_input
    x = base(x, training=False)
    x = layers.GlobalAveragePooling2D()(x)
    x = layers.Dropout(0.3)(x)
    outputs = layers.Dense(1, activation="sigmoid", name="p_flood")(x)
    model = keras.Model(inputs, outputs)

    n_flood = sum(y_tr)
    n_non = len(y_tr) - n_flood
    class_weight = {0: len(y_tr) / (2 * n_non), 1: len(y_tr) / (2 * n_flood)}
    cbs = [keras.callbacks.EarlyStopping(monitor="val_loss", patience=4, restore_best_weights=True),
           keras.callbacks.ReduceLROnPlateau(monitor="val_loss", factor=0.5, patience=2)]
    metrics = ["accuracy", keras.metrics.Precision(name="precision"), keras.metrics.Recall(name="recall")]

    model.compile(optimizer=keras.optimizers.Adam(1e-3), loss="binary_crossentropy", metrics=metrics)
    model.fit(train_ds, validation_data=val_ds, epochs=args.epochs, class_weight=class_weight, callbacks=cbs)

    if args.finetune_epochs > 0:
        base.trainable = True
        for layer in base.layers[:-30]:
            layer.trainable = False
        model.compile(optimizer=keras.optimizers.Adam(1e-5), loss="binary_crossentropy", metrics=metrics)
        model.fit(train_ds, validation_data=val_ds, epochs=args.finetune_epochs, class_weight=class_weight, callbacks=cbs)

    p_flood = model.predict(test_ds, verbose=0).ravel()
    result = report_metrics(np.array(y_te), (p_flood >= 0.5).astype(int), {
        "backend": "keras", "train_images": len(p_tr), "validation_images": len(p_va)})

    config.MODEL_DIR.mkdir(parents=True, exist_ok=True)
    out = config.KERAS_MODEL_PATHS[0]
    model.save(out)
    config.LABELS_PATH.write_text(json.dumps(
        {"classes": ["Non-Flood", "Flood"], "positive_class": "Flood",
         "note": "sigmoid output = P(Flood); model input is 0-255 RGB 224x224, scaling is inside the model"}, indent=2))
    (config.MODEL_DIR / "metrics_keras.json").write_text(json.dumps(result, indent=2))
    print(f"\nSaved model -> {out}")


if __name__ == "__main__":
    main()
