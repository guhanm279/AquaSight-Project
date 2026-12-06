# Dataset

Put real photos here (JPG/PNG/WebP):

* `flood/`      water-covered roads, waterlogged streets, submerged vehicles, overflowing drains
* `non_flood/`  dry roads, light rain, wet-but-not-flooded roads, puddles, reflections, normal traffic

Aim for 300–500 per class with variety: day/night, many roads, many phones, different rain levels.
**Include hard negatives** (puddles, wet asphalt, reflections) — they are what cause false alerts.

Then audit and train:

    python ai_model/prepare_dataset.py --quarantine-duplicates
    python ai_model/train_lite.py            # CPU, ~1 minute
    python ai_model/train_model.py           # MobileNetV2 (pip install -r requirements-tf.txt; Colab recommended)

Check each source's licence before using or sharing images, and record it in `dataset_info.csv`.
Photos of your own campus taken on your own phones are the best data you can add.
