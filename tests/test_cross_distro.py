from __future__ import annotations

import subprocess
import unittest
from unittest.mock import patch

from nexus.packages.generic import inspect_updates
from nexus.packages.pacman import PackageManagerError
from nexus.platform import PackageBackend


class CrossDistroPackageTests(unittest.TestCase):
    def test_apt_update_output(self) -> None:
        backend = PackageBackend("apt", "apt", ("apt", "list", "--upgradable"), ("apt", "upgrade"))
        result = subprocess.CompletedProcess([], 0, "Listing...\nopenssl/stable 3.5.2 amd64 [upgradable from: 3.5.1]\n", "")
        updates = inspect_updates(backend, runner=lambda command: result)
        self.assertEqual([(item.name, item.current_version, item.available_version) for item in updates], [("openssl", "3.5.1", "3.5.2")])

    def test_dnf_check_update_output(self) -> None:
        # dnf check-update uses the shared "list" layout: package.arch,
        # available version, repository. The installed version is not printed.
        backend = PackageBackend("dnf", "dnf", ("dnf", "check-update"), ("dnf", "upgrade"))
        output = (
            "zlib.x86_64                        1.2.13-3.fc40        updates\n"
            "NetworkManager.x86_64              1:1.46.0-1.fc40      updates\n"
            "Obsoleting Packages\n"
            "kernel-core.x86_64                 6.8.5-201.fc40      @local-repo\n"
        )
        result = subprocess.CompletedProcess([], 100, output, "")
        updates = inspect_updates(backend, runner=lambda command: result)
        self.assertEqual([(item.name, item.current_version, item.available_version, item.repository) for item in updates], [
            ("zlib.x86_64", "", "1.2.13-3.fc40", "updates"),
            ("NetworkManager.x86_64", "", "1:1.46.0-1.fc40", "updates"),
        ])

    def test_yum_check_update_output(self) -> None:
        backend = PackageBackend("yum", "yum", ("yum", "check-update"), ("yum", "update"))
        result = subprocess.CompletedProcess([], 100, "openssl.x86_64    1:3.2.2-1.el9    baseos\n", "")
        updates = inspect_updates(backend, runner=lambda command: result)
        self.assertEqual([(item.name, item.available_version, item.repository) for item in updates], [("openssl.x86_64", "1:3.2.2-1.el9", "baseos")])

    def test_zypper_list_updates_output(self) -> None:
        # zypper list-updates columns:
        # S | Repository | Name | Current Version | Available Version | Arch
        backend = PackageBackend("zypper", "zypper", ("zypper", "list-updates"), ("zypper", "update"))
        output = (
            "S | Repository             | Name    | Current Version | Available Version | Arch\n"
            "--+------------------------+---------+-----------------+-------------------+-------\n"
            "v | Main Update Repository | zlib    | 1.2.13-1.1      | 1.2.13-1.2        | x86_64\n"
            "No updates found.\n"
        )
        result = subprocess.CompletedProcess([], 0, output, "")
        updates = inspect_updates(backend, runner=lambda command: result)
        self.assertEqual([(item.name, item.current_version, item.available_version, item.repository) for item in updates], [
            ("zlib", "1.2.13-1.1", "1.2.13-1.2", "Main Update Repository"),
        ])

    def test_unknown_backend_has_no_guessing(self) -> None:
        backend = PackageBackend("unknown", "unknown", ("unknown", "inspect"), ("unknown", "update"))
        result = subprocess.CompletedProcess([], 0, "mystery-package 1.0 -> 2.0 extra tokens\n", "")
        with patch("nexus.packages.generic._runner", return_value=result):
            self.assertEqual(inspect_updates(backend), [])

    def test_unexpected_exit_code_raises_instead_of_guessing(self) -> None:
        backend = PackageBackend("unknown", "unknown", ("unknown", "inspect"), ("unknown", "update"))
        result = subprocess.CompletedProcess([], 127, "", "not found")
        with patch("nexus.packages.generic._runner", return_value=result):
            with self.assertRaises(PackageManagerError):
                inspect_updates(backend)


if __name__ == "__main__":
    unittest.main()
