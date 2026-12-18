LABELS={"action_required":"AI_ASSISTANT/Action-Required","approval":"AI_ASSISTANT/Approval","technical":"AI_ASSISTANT/Technical","meeting":"AI_ASSISTANT/Meeting","escalation":"AI_ASSISTANT/Critical","followup":"AI_ASSISTANT/Follow-Up","information":"AI_ASSISTANT/FYI","notification":"AI_ASSISTANT/Notification","personal":"AI_ASSISTANT/Personal","marketing":"AI_ASSISTANT/Marketing","spam":"AI_ASSISTANT/Spam","other":"AI_ASSISTANT/Other"}
def ensure_label(service,name):
    labels=service.users().labels().list(userId="me").execute().get("labels",[])
    found=next((x for x in labels if x["name"]==name),None)
    if found: return found["id"]
    return service.users().labels().create(userId="me",body={"name":name,"labelListVisibility":"labelShow","messageListVisibility":"show"}).execute()["id"]
def apply_category(service,message_id,category):
    name=LABELS.get(category,"AI_ASSISTANT/Other")
    label_id=ensure_label(service,name)
    service.users().messages().modify(userId="me",id=message_id,body={"addLabelIds":[label_id]}).execute()
    return name, label_id
