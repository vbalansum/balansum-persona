"""Private validation endpoint. No storage, payments or production account."""
import rules_v2 as rules

def handler(event, context):
    if event == {'action':'test'}:
        return rules.self_test()
    if not isinstance(event,dict) or event.get('action')!='validate':
        return {'valid':False}
    try:
        rules.phone(event['phone'])
        rules.contact(event['contact_method'],event['contact_details'],event['phone'])
        r=rules.review(event['choices'],event['fields'])
        return {'valid':r['ready'],'issues':r['issues'],'saved':False}
    except (ValueError,TypeError,KeyError,AttributeError):
        return {'valid':False,'saved':False}
