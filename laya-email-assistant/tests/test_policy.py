from app.laya.policy import normalize,apply_policy

def fixture(phishing=0.01,review=0.01,confidence=.9,action="investigate"):
 return {"answers":{"category":{"choice":"technical","confidence":confidence,"probabilities":{"technical":.9}},"intent":{"choice":"report_problem"},"priority":{"score":2.6,"probabilities":{"2":.3,"3":.7}},"action":{"choice":action},"requires_reminder":{"noul":.95},"requires_reply":{"noul":.8},"has_deadline":{"noul":.9},"phishing":{"noul":phishing},"human_review":{"noul":review}}}
def test_normalize_and_accept():
 p=normalize(fixture()); assert p["priority"]==3; assert apply_policy(p)["decision"]=="INVESTIGATE"
def test_phishing_blocks(): assert apply_policy(normalize(fixture(phishing=.95)))["decision"]=="SECURITY_REVIEW"
def test_review_blocks(): assert apply_policy(normalize(fixture(review=.9)))["decision"]=="HUMAN_REVIEW"
def test_low_confidence_blocks(): assert apply_policy(normalize(fixture(confidence=.2)))["decision"]=="HUMAN_REVIEW"
def test_approval_blocks(): assert apply_policy(normalize(fixture(action="approve")))["decision"]=="APPROVAL_REVIEW"
