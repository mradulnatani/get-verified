"""Comprehensive tests for Get Verified."""

from __future__ import annotations

import io
import json
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image

from get_verified import create_app
from get_verified.services.mailer import is_valid_email, render_template_text
from get_verified.services.storage import StorageError, resolve_safe_path


def _make_png_bytes(width: int = 400, height: int = 300, color: str = "white") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=color).save(buf, format="PNG")
    return buf.getvalue()


class GetVerifiedTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.app = create_app(
            {
                "TESTING": True,
                "UPLOAD_DIR": base / "uploads",
                "TEMPLATE_DIR": base / "templates_json",
                "GENERATED_DIR": base / "generated",
                "EMAIL_HOST": "smtp.example.com",
                "EMAIL_PORT": 587,
                "EMAIL_USER": "sender@example.com",
                "EMAIL_PASSWORD": "secret",
                "EMAIL_USE_TLS": True,
                "EMAIL_FROM_NAME": "Test Org",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _upload_sample_pair(self, csv_content: bytes | None = None, img_name: str = "cert.png", csv_name: str = "people.csv"):
        if csv_content is None:
            csv_content = b"Name, Email ,Course\nAlice Smith,alice@example.com,Python\nBob Jones,invalid-email,Flask\n"
        return self.client.post(
            "/upload",
            data={
                "imageFile": (io.BytesIO(_make_png_bytes()), img_name),
                "csvFile": (io.BytesIO(csv_content), csv_name),
            },
            content_type="multipart/form-data",
            follow_redirects=False,
        )

    def test_security_path_traversal_blocked(self) -> None:
        base = Path(self.tmp.name) / "uploads"
        base.mkdir(parents=True, exist_ok=True)
        with self.assertRaises(StorageError):
            resolve_safe_path(base, "../secret.txt")
        with self.assertRaises(StorageError):
            resolve_safe_path(base, "/etc/passwd")
        with self.assertRaises(StorageError):
            resolve_safe_path(base, "a\x00b.png")

        res = self.client.get("/uploads/..%2Fconfig.py")
        self.assertIn(res.status_code, (400, 404))

    def test_upload_redirects_to_editor_and_sanitizes_names(self) -> None:
        res = self._upload_sample_pair(img_name="my cert (1).png", csv_name="test list.csv")
        self.assertEqual(res.status_code, 302)
        self.assertIn("/editor?", res.headers["Location"])
        self.assertIn("image=my_cert_1.png", res.headers["Location"])
        self.assertIn("csv=test_list.csv", res.headers["Location"])

        editor_res = self.client.get(res.headers["Location"])
        self.assertEqual(editor_res.status_code, 200)
        self.assertIn(b"Template Editor", editor_res.data)

    def test_upload_rejects_fake_image(self) -> None:
        res = self.client.post(
            "/upload",
            data={"imageFile": (io.BytesIO(b"not-an-image"), "fake.png")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"not a valid image", res.data)

    def test_csv_preview_and_email_detection(self) -> None:
        self._upload_sample_pair()
        res = self.client.get("/csvs/people.csv")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"Alice Smith", res.data)
        self.assertIn(b"Email", res.data)
        # 1 invalid email ("invalid-email")
        self.assertIn(b">1<", res.data)

    def test_template_crud_duplicate_and_unique_placements(self) -> None:
        self._upload_sample_pair()
        payload = {
            "name": "Workshop Certificate",
            "image": "cert.png",
            "csv": "people.csv",
            "placements": [
                {"id": "p1", "kind": "column", "col": "Name", "x": 0.5, "y": 0.4, "font_size": 36, "color": "#112233", "align": "center", "font_family": "serif", "bold": True, "italic": False},
                {"id": "p2", "kind": "column", "col": "Name", "x": 0.2, "y": 0.8, "font_size": 18, "color": "#000000", "align": "left", "font_family": "mono", "bold": False, "italic": True},
                {"id": "p3", "kind": "static", "text": "Verified", "x": 0.9, "y": 0.9, "font_size": 16, "color": "#4a6cf7", "align": "right", "font_family": "sans", "bold": True, "italic": False},
            ],
        }
        create_res = self.client.post("/api/templates", json=payload)
        self.assertEqual(create_res.status_code, 201)
        tpl = create_res.get_json()["template"]
        tid = tpl["id"]
        self.assertEqual(len(tpl["placements"]), 3)

        # Update
        payload["name"] = "Updated Workshop Certificate"
        upd_res = self.client.put(f"/api/templates/{tid}", json=payload)
        self.assertEqual(upd_res.status_code, 200)
        self.assertEqual(upd_res.get_json()["template"]["name"], "Updated Workshop Certificate")

        # Duplicate
        dup_res = self.client.post(f"/templates/{tid}/duplicate", follow_redirects=True)
        self.assertEqual(dup_res.status_code, 200)
        self.assertIn(b"(Copy)", dup_res.data)

        # Live server-side preview renders PNG bytes
        prev_res = self.client.post(
            "/api/preview-row",
            json={"image": "cert.png", "csv": "people.csv", "row_index": 0, "placements": payload["placements"]},
        )
        self.assertEqual(prev_res.status_code, 200)
        self.assertEqual(prev_res.mimetype, "image/png")
        with Image.open(io.BytesIO(prev_res.data)) as img:
            self.assertEqual(img.size, (400, 300))

    def test_batch_generation_png_pdf_and_zip(self) -> None:
        self._upload_sample_pair()
        tpl_res = self.client.post(
            "/api/templates",
            json={
                "name": "Badge",
                "image": "cert.png",
                "csv": "people.csv",
                "placements": [
                    {"id": "p1", "kind": "column", "col": "Name", "x": 0.5, "y": 0.5, "font_size": 32, "color": "#000000", "align": "center", "font_family": "sans", "bold": True},
                ],
            },
        )
        tid = tpl_res.get_json()["template"]["id"]

        # PNG batch
        batch_res = self.client.post("/api/batches", json={"template_id": tid, "output_format": "png"})
        self.assertEqual(batch_res.status_code, 201)
        batch_data = batch_res.get_json()
        self.assertEqual(batch_data["count"], 2)
        bid = batch_data["batch_id"]

        # Preview page shows recipients
        preview_res = self.client.get(f"/preview/{bid}")
        self.assertEqual(preview_res.status_code, 200)
        self.assertIn(b"Alice Smith", preview_res.data)
        self.assertIn(b"Bob Jones", preview_res.data)

        # ZIP download contains 2 PNGs
        zip_res = self.client.get(f"/batches/{bid}/download")
        self.assertEqual(zip_res.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(zip_res.data)) as zf:
            names = zf.namelist()
            self.assertEqual(len(names), 2)
            self.assertTrue(all(n.endswith(".png") for n in names))

        # PDF batch
        pdf_res = self.client.post("/api/batches", json={"template_id": tid, "output_format": "pdf"})
        self.assertEqual(pdf_res.status_code, 201)
        pdf_bid = pdf_res.get_json()["batch_id"]
        pdf_zip = self.client.get(f"/batches/{pdf_bid}/download")
        with zipfile.ZipFile(io.BytesIO(pdf_zip.data)) as zf:
            self.assertTrue(all(n.endswith(".pdf") for n in zf.namelist()))

    def test_mailer_reuses_smtp_connection_and_tracks_status(self) -> None:
        self._upload_sample_pair(
            csv_content=b"Name,Email,Course\nAlice,alice@example.com,Python\nBob,bad-email,SQL\nCarol,carol@example.com,Go\n"
        )
        tpl_res = self.client.post(
            "/api/templates",
            json={
                "name": "Course Cert",
                "image": "cert.png",
                "csv": "people.csv",
                "placements": [{"id": "p1", "kind": "column", "col": "Name", "x": 0.5, "y": 0.5, "font_size": 30, "color": "#000000", "align": "center"}],
            },
        )
        tid = tpl_res.get_json()["template"]["id"]
        bid = self.client.post("/api/batches", json={"template_id": tid}).get_json()["batch_id"]

        fake_smtp = MagicMock()
        with patch("get_verified.services.mailer.smtplib.SMTP", return_value=fake_smtp) as mock_smtp_cls:
            start_res = self.client.post(
                f"/api/batches/{bid}/send-emails",
                json={"subject": "Hi {Name} - {Course}", "body": "Attached for {Name}."},
            )
            self.assertEqual(start_res.status_code, 202)

            # Wait for background worker
            for _ in range(50):
                st = self.client.get(f"/api/batches/{bid}/email-status").get_json()
                if st["job"] and not st["job"]["running"]:
                    break
                time.sleep(0.05)

        # Single SMTP connection opened and reused for Alice + Carol
        self.assertEqual(mock_smtp_cls.call_count, 1)
        self.assertEqual(fake_smtp.send_message.call_count, 2)
        fake_smtp.quit.assert_called_once()

        self.assertEqual(st["counts"]["sent"], 2)
        self.assertEqual(st["counts"]["failed"], 1)
        self.assertEqual(st["counts"]["pending"], 0)

        # Verify placeholder substitution in first sent message
        sent_msg = fake_smtp.send_message.call_args_list[0].args[0]
        self.assertEqual(sent_msg["Subject"], "Hi Alice - Python")
        self.assertEqual(sent_msg["To"], "alice@example.com")

    def test_placeholder_and_email_helpers(self) -> None:
        self.assertTrue(is_valid_email("user@domain.org"))
        self.assertFalse(is_valid_email("not-an-email"))
        self.assertFalse(is_valid_email(""))
        rendered = render_template_text("Hello {name}, welcome to {Course} ({missing})", {"Name": "Mradul", "Course": "AI"})
        self.assertEqual(rendered, "Hello Mradul, welcome to AI ({missing})")


if __name__ == "__main__":
    unittest.main()
