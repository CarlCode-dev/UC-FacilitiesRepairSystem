"""
Image storage for issue photos.

- Local (default): files go to static/uploads, same as before.
- Online (Vercel): when SUPABASE_URL and SUPABASE_SERVICE_KEY are set, files go
  to a public Supabase Storage bucket, because Vercel cannot keep uploaded files.
"""

import os
import urllib.request

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_SERVICE_KEY = os.environ.get("SUPABASE_SERVICE_KEY", "").strip()
SUPABASE_BUCKET = os.environ.get("SUPABASE_BUCKET", "issue-images").strip()

def use_supabase():
    return bool(SUPABASE_URL and SUPABASE_SERVICE_KEY)

def save_bytes(filename, data, content_type):
    """Stores the image and returns the URL/path to save in REQUEST.image_url."""
    if use_supabase():
        return _upload_to_supabase(filename, data, content_type)

    upload_dir = os.path.join(os.path.dirname(__file__), "static", "uploads")
    os.makedirs(upload_dir, exist_ok=True)
    with open(os.path.join(upload_dir, filename), "wb") as f:
        f.write(data)
    return f"/static/uploads/{filename}"

def _upload_to_supabase(filename, data, content_type):
    headers = {
        "apikey": SUPABASE_SERVICE_KEY,
        "Content-Type": content_type,
        "x-upsert": "true",
    }
    # Legacy service_role keys are JWTs and also go in Authorization.
    if SUPABASE_SERVICE_KEY.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {SUPABASE_SERVICE_KEY}"

    req = urllib.request.Request(
        f"{SUPABASE_URL}/storage/v1/object/{SUPABASE_BUCKET}/{filename}",
        data=data,
        method="POST",
        headers=headers,
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        resp.read()
    return f"{SUPABASE_URL}/storage/v1/object/public/{SUPABASE_BUCKET}/{filename}"
