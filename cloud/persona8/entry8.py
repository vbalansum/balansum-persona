"""Private Persona 8 integration endpoint. Synthetic data only."""
import preview8

def handler(event, context):
    if event == {'action':'storage_test'}:
        try:
            from storage8 import probe
            return probe(context.token['access_token'])
        except Exception as exc:
            import traceback
            return {'failure':type(exc).__name__,'code':str(getattr(exc,'code',''))[:8],
                    'lines':[e.lineno for e in traceback.extract_tb(exc.__traceback__) if e.filename.endswith('storage8.py')]}
    return preview8.handler(event,context)
