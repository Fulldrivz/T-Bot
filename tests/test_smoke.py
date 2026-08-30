import sys


def test_python_version_est_313_ou_plus():
    assert sys.version_info >= (3, 13), f"interpreteur trop ancien: {sys.version}"


def test_magasin_de_certificats_non_vide():
    import os
    import ssl

    paths = ssl.get_default_verify_paths()
    cafile_ok = bool(paths.cafile) and os.path.exists(paths.cafile)
    capath_ok = (
        bool(paths.capath) and os.path.isdir(paths.capath) and bool(os.listdir(paths.capath))
    )
    assert cafile_ok or capath_ok, (
        "magasin de certificats vide — c'est la cause racine du bug SSL du legacy. "
        "Utiliser /opt/homebrew/bin/python3.13, pas python3 (3.14 framework)."
    )


def test_paquet_tbot_importable():
    import tbot

    assert tbot is not None
