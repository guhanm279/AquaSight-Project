
import json
import urllib.request
import urllib.error
import config

token, chat_id = config.telegram_credentials()

if not token or not chat_id:
    print("Missing bot token or chat ID in .env")
    raise SystemExit

def test(method, data=None):
    url = f"https://api.telegram.org/bot{token}/{method}"
    request = urllib.request.Request(
        url,
        data=json.dumps(data).encode() if data else None,
        headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            print(method, response.status, response.read().decode())
    except urllib.error.HTTPError as e:
        print(method, e.code, e.read().decode())

test("getMe")
test("sendMessage", {
    "chat_id": 9212941279,
    "text": "AquaSight Telegram connection test"
})
