def _prob(answer, field):
    value=answer.get(field, 0)
    try: return float(value)
    except (TypeError,ValueError): return 0.0

def normalize(result):
    a=result["answers"]
    category=a["category"].get("choice","other")
    intent=a["intent"].get("choice","other")
    action=a["action"].get("choice","review")
    priority=int(round(float(a["priority"].get("score",1))))
    priority=max(0,min(3,priority))
    return {"category":category,"intent":intent,"action":action,"priority":priority,
      "category_confidence":a["category"].get("confidence"),
      "category_probabilities":a["category"].get("probabilities",{}),
      "requires_reminder":_prob(a["requires_reminder"],"noul"),
      "requires_reply":_prob(a["requires_reply"],"noul"),
      "has_deadline":_prob(a["has_deadline"],"noul"),
      "phishing":_prob(a["phishing"],"noul"),
      "human_review":_prob(a["human_review"],"noul"),
      "raw":result}

def apply_policy(p):
    if p["phishing"] >= .80: return {"decision":"SECURITY_REVIEW","execute":False,"reason":"phishing risk"}
    if p["human_review"] >= .70: return {"decision":"HUMAN_REVIEW","execute":False,"reason":"model requested review"}
    if p["category_confidence"] is None or p["category_confidence"] < .55: return {"decision":"HUMAN_REVIEW","execute":False,"reason":"uncertain category"}
    if p["action"] == "approve": return {"decision":"APPROVAL_REVIEW","execute":False,"reason":"approval always requires human action"}
    return {"decision":p["action"].upper(),"execute":p["action"] in {"read","none"},"reason":"policy accepted"}
