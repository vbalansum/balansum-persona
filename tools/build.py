"""Bundle the allowlisted runtime only. Never deploy from this script."""
from pathlib import Path
import json, zipfile
root=Path(__file__).resolve().parents[1]
out=root/'dist'
out.mkdir(exist_ok=True)
files=json.loads((root/'tools/runtime-files.json').read_text())
for version in ('7.4.1','7.4.2'):
    dest=out/f'Balansum-{version}.zip'
    with zipfile.ZipFile(dest,'w',zipfile.ZIP_DEFLATED) as z:
        for name in files:
            if Path(name).name!=name or name.startswith('test_'): raise ValueError(name)
            older=root/'versions'/version/name
            src=older if older.is_file() else root/'backend'/name
            z.write(src,name)
    with zipfile.ZipFile(dest) as z:
        assert not z.testzip() and sorted(z.namelist())==files
    print(dest)

