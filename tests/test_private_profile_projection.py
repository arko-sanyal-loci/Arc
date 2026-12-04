from unittest.mock import patch

from core.profiles import public_profiles


def test_public_directory_excludes_private_media_and_unapproved_links():
    private = {"id": "owner", "name": "Owner", "kind": "person", "role": "admin",
               "summary": "private biography", "public_summary": "display biography",
               "face_embedding": [0.1, 0.2], "consent": {"face": True},
               "media_path": "/private/face.png", "admin_token": "secret",
               "works": [{"title": "private", "url": "https://private.example"},
                         {"title": "public", "url": "https://example.org", "visibility": "public"}]}
    with patch("core.profiles.load_profiles", return_value=[private]):
        exposed = public_profiles()
    assert exposed[0]["summary"] == "display biography"
    assert exposed[0]["works"] == [{"title": "public", "url": "https://example.org"}]
    assert "private biography" not in str(exposed)
    assert "face_embedding" not in str(exposed)
    assert "admin_token" not in str(exposed)
    assert "private.example" not in str(exposed)
