"""Run with python -m unittest discover -s scripts -p test_check_k3s.py."""

import unittest
from unittest.mock import patch

from check_k3s import boundary, check


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        self.image = "studio@sha256:" + "1" * 64
        self.data = {
            "metadata": {"generation": 2},
            "spec": {
                "template": {
                    "spec": {"containers": [{"name": "studio", "image": self.image}]}
                }
            },
            "status": {
                "observedGeneration": 2,
                "replicas": 1,
                "updatedReplicas": 1,
                "readyReplicas": 1,
                "availableReplicas": 1,
            },
        }

    def test_rollout(self):
        check(self.data, "studio", self.image)
        for key in self.data["status"]:
            with self.subTest(key=key), patch.dict(self.data["status"], {key: 0}):
                with self.assertRaises(SystemExit):
                    check(self.data, "studio", self.image)

    def test_wrong_image(self):
        with self.assertRaises(SystemExit):
            check(self.data, "studio", "unrelated")

    @patch("check_k3s.HTTPSConnection")
    def test_signed_out(self, connection):
        response = connection.return_value.getresponse.return_value
        response.status = 401
        response.read.return_value = b"Sign in"
        response.getheader.return_value = "no-store"
        boundary("https://pilot.example.com")
        response.status = 302
        with self.assertRaises(SystemExit):
            boundary("https://pilot.example.com")

    @patch("check_k3s.HTTPSConnection")
    def test_reject_credentials(self, connection):
        with self.assertRaises(SystemExit):
            boundary("https://user:pass@example.com")
        connection.assert_not_called()
