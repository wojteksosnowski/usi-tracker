"""image_resolver against real files in tmp_path (no mocks)."""
from python_worker.services.image_resolver import resolve_images


def _touch(root, *rel):
    p = root.joinpath(*rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"\xff\xd8\xff")
    return p


def test_image_paths_resolved_in_order_and_cover_first(tmp_path):
    pub, inv = tmp_path / "USI", tmp_path / "inv"
    _touch(pub, "dev", "inv", "cover.jpg")
    _touch(pub, "dev", "inv", "b.png")
    usi = {"image_paths": ["/Public/USI/dev/inv/cover.jpg", "/Public/USI/dev/inv/b.png"]}
    assert resolve_images(usi, inv, pub) == ["/api/image/dev/inv/cover.jpg", "/api/image/dev/inv/b.png"]


def test_missing_file_raw_url_and_unsafe_name_are_dropped(tmp_path):
    pub = tmp_path / "USI"
    _touch(pub, "dev", "inv", "ok.jpg")
    _touch(pub, "dev", "inv", "has space.jpg")
    usi = {"image_paths": [
        "https://cdn.example.com/leak.jpg",
        "/Public/USI/dev/inv/gone.jpg",
        "/Public/USI/dev/inv/has space.jpg",
        "/Public/USI/dev/inv/ok.jpg",
    ]}
    assert resolve_images(usi, tmp_path, pub) == ["/api/image/dev/inv/ok.jpg"]


def test_parent_directory_segments_never_escape_public_dir(tmp_path):
    pub = tmp_path / "USI"
    pub.mkdir()
    (tmp_path / "secret.jpg").write_bytes(b"x")  # exists next to the public dir, outside it
    usi = {"image_paths": ["/Public/USI/../secret.jpg"]}
    assert resolve_images(usi, tmp_path, pub) == []


def test_deleted_paths_are_filtered(tmp_path):
    pub = tmp_path / "USI"
    _touch(pub, "dev", "inv", "a.jpg")
    _touch(pub, "dev", "inv", "b.jpg")
    usi = {"image_paths": ["/Public/USI/dev/inv/a.jpg", "/Public/USI/dev/inv/b.jpg"]}
    assert resolve_images(usi, tmp_path, pub, deleted_paths={"/api/image/dev/inv/a.jpg"}) == ["/api/image/dev/inv/b.jpg"]


def test_legacy_ratings_imglist_is_used_when_no_image_paths(tmp_path):
    pub = tmp_path / "USI"
    _touch(pub, "dev", "inv", "x.jpg")
    _touch(pub, "dev", "inv", "y.jpg")
    usi = {"ratings": {"imgList": "dev/inv/x.jpg, dev/inv/y.jpg"}}
    assert resolve_images(usi, tmp_path, pub) == ["/api/image/dev/inv/x.jpg", "/api/image/dev/inv/y.jpg"]


def test_fallback_scans_directory_from_photos_when_paths_fail(tmp_path):
    pub = tmp_path / "USI"
    _touch(pub, "dev", "sub", "inv", "2.jpg")
    _touch(pub, "dev", "sub", "inv", "1.webp")
    _touch(pub, "dev", "sub", "inv", "notes.txt")        # not an image
    _touch(pub, "dev", "sub", "inv", "bad name.jpg")     # unsafe name
    usi = {
        "image_paths": ["/Public/USI/dev/sub/inv/missing.jpg"],  # all rejected -> fallback
        "photos": ["/api/image/dev/sub/inv/missing.jpg"],
    }
    assert resolve_images(usi, tmp_path, pub) == ["/api/image/dev/sub/inv/1.webp", "/api/image/dev/sub/inv/2.jpg"]


def test_fallback_respects_deleted_and_returns_empty_without_directory(tmp_path):
    pub = tmp_path / "USI"
    _touch(pub, "dev", "inv", "1.jpg")
    _touch(pub, "dev", "inv", "2.jpg")
    usi = {"photos": ["/api/image/dev/inv/1.jpg"]}
    assert resolve_images(usi, tmp_path, pub, deleted_paths={"/api/image/dev/inv/1.jpg"}) == ["/api/image/dev/inv/2.jpg"]
    assert resolve_images({"photos": ["/api/image/nope/none/1.jpg"]}, tmp_path, pub) == []
    assert resolve_images({}, tmp_path, pub) == []
