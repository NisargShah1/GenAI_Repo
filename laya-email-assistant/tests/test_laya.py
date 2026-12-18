
import requests

url = "http://localhost:11434/v1/systemone"

payload = {
    "model": "laya",
    "state": {
        "subject": "Production API failure",
        "body": "Production API is down. Please investigate immediately."
    },
    "questions": {
        "priority": {
            "type": "choice",
            "instructions": "What is the priority?",
            "criteria": {
                "critical": "Production is down",
                "high": "Important issue",
                "medium": "Normal request",
                "low": "Informational"
            }
        },
        "action_required": {
            "type": "noul",
            "instructions": "Does this email require action?"
        }
    }
}

response = requests.post(
    url,
    json=payload,
    timeout=120
)

response.raise_for_status()

print(response.json())
