
import requests

SERVER_IP = "192.168.200.125"  # Replace with server PC IP
MODEL = "qwen2.5:3b"

url = f"http://{SERVER_IP}:11434/api/chat"

while True:
    prompt = input("\nYou: ")

    if prompt.lower() in ["exit", "quit"]:
        break

    response = requests.post(
        url,
        json={
            "model": "qwen2.5:3b",
            "messages": [
                {"role": "user", "content": prompt}
            ],
            "stream": False
        },
        timeout=120
    )

    response.raise_for_status()

    result = response.json()
    print("\nAI:", result["message"]["content"])
