#!/usr/bin/env python3
"""Publish one album to the albums site.

  python3 tools/build_album.py --pdf FILE --title "שם האלבום" [--cover front|none]
                               [--id ID] [--code CODE] [--codes-file FILE]

- The PDF has one spread (two pages side by side) per page.
- --cover front (default): the first PDF page is the front cover (shown on the left page
  of the opening spread) and the right half of the first PDF page is the back cover
  (shown on the right page of the last spread). --cover none: no covers.
- The book turns left-to-right.
- Writes albums/<id>.json (encrypted with the client code) and adds the id to manifest.json.
- Prints the client code. The code is appended to --codes-file, which must stay OUTSIDE the repo.
"""
import argparse, base64, hashlib, json, os, pathlib, secrets, subprocess, tempfile
from io import BytesIO
from PIL import Image
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

HERE = pathlib.Path(__file__).resolve().parent
SITE = HERE.parent
ALPH = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
ITER = 600000
W, H = 1600, 561          # one spread
HALF = W // 2
PAPER = (244, 238, 226)

def gen_code():
    raw = "".join(secrets.choice(ALPH) for _ in range(16))
    return "-".join(raw[i:i + 4] for i in range(0, 16, 4))

def norm(code):
    return code.replace("-", "").replace(" ", "").upper()

def fit_cover(im, w, h, anchor="center"):
    im = im.convert("RGB")
    s = max(w / im.width, h / im.height)
    im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    x = 0 if anchor == "left" else (im.width - w) // 2
    y = (im.height - h) // 2
    return im.crop((x, y, x + w, y + h))

def spread(left=None, right=None):
    s = Image.new("RGB", (W, H), PAPER)
    if left is not None:
        s.paste(left, (0, 0))
    if right is not None:
        s.paste(right, (HALF, 0))
    return s

def data_uri(im):
    buf = BytesIO()
    im.save(buf, "JPEG", quality=86)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--cover", choices=["front", "none"], default="front")
    ap.add_argument("--id")
    ap.add_argument("--code")
    ap.add_argument("--codes-file", default=os.path.expanduser("~/albums-private/codes.txt"))
    a = ap.parse_args()

    album_id = a.id or secrets.token_hex(6)
    code = a.code or gen_code()

    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        subprocess.run(["pdftoppm", "-jpeg", "-jpegopt", "quality=90",
                        "-scale-to-x", str(W), "-scale-to-y", "-1", a.pdf, str(tmp / "p")], check=True)
        pages = [Image.open(p) for p in sorted(tmp.glob("p-*.jpg"))]

    front = back = None
    if a.cover == "front":
        # first PDF page is a cover spread: left half = front cover, right half = back cover
        cov = pages[0].convert("RGB")
        if cov.size != (W, H):
            cov = fit_cover(cov, W, H)
        front, back = cov.crop((0, 0, HALF, H)), cov.crop((HALF, 0, W, H))
        pages = pages[1:]

    spreads = []
    # left-to-right book: the cover sits on the left page of the first spread
    spreads.append(spread(fit_cover(front, HALF, H, anchor="left"), None) if front else spread())
    for p in pages:
        spreads.append(p.convert("RGB") if p.size == (W, H) else fit_cover(p, W, H))
    spreads.append(spread(None, back) if back else spread())

    html = (HERE / "template.html").read_text(encoding="utf-8")
    sound = "data:audio/mpeg;base64," + base64.b64encode((HERE / "page-turn.mp3").read_bytes()).decode()
    html = (html.replace("{{SOUND_URI}}", sound)
                .replace("{{TITLE_JSON}}", json.dumps(a.title, ensure_ascii=False))
                .replace("{{IMGS_JSON}}", json.dumps([data_uri(s) for s in spreads]))
                .replace("{{TITLE}}", a.title))
    assert "{{" not in html

    salt, iv = os.urandom(16), os.urandom(12)
    key = hashlib.pbkdf2_hmac("sha256", norm(code).encode(), salt, ITER, dklen=32)
    ct = AESGCM(key).encrypt(iv, html.encode("utf-8"), None)
    out = SITE / "albums"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{album_id}.json").write_text(json.dumps({
        "v": 1, "iter": ITER,
        "salt": base64.b64encode(salt).decode(),
        "iv": base64.b64encode(iv).decode(),
        "ct": base64.b64encode(ct).decode()}))
    mf = out / "manifest.json"
    ids = json.loads(mf.read_text()) if mf.exists() else []
    if album_id not in ids:
        ids.append(album_id)
    mf.write_text(json.dumps(ids))

    cf = pathlib.Path(a.codes_file)
    cf.parent.mkdir(parents=True, exist_ok=True)
    with cf.open("a", encoding="utf-8") as f:
        f.write(f"{album_id}\t{code}\t{a.title}\n")

    print(json.dumps({"id": album_id, "code": code, "title": a.title, "spreads": len(spreads)}, ensure_ascii=False))

if __name__ == "__main__":
    main()
