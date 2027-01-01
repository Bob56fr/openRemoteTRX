# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Identité de la station pour l'accès par Internet : state_dir/remote_access/.

- `station.key` : clé Ed25519 qui identifie la station auprès du relais (jamais envoyée, jamais dans station.toml) ;
- `tls.key` : clé EC P-256 du certificat de `<id>.acces.rf-diy.com` (le relais ne voit que la CSR) ;
- `cert.pem` : chaîne signée par Let's Encrypt, reçue du relais et VÉRIFIÉE (nom, clé, dates) avant d'être gardée ;
- `etat.json` : état lisible par la console (identifiant, adresse, connexion, échéance), sans aucun secret.
Fichiers de clés en 0600 (compte de la passerelle). Copier ce dossier sur une autre station la ferait passer pour
celle-ci : ne jamais le copier.
"""
from __future__ import annotations

import json
import os
import ssl
import time
from datetime import datetime, timezone
from pathlib import Path

from .protocol import station_name, valid_id

RENEW_BEFORE_S = 30 * 86400          # nouveau certificat à 30 jours de l'échéance (§ 7)
FOLDER = "remote_access"             # dans le dossier d'état
STATE_FILE = "etat.json"             # lu par openRemoteTRX Console (menu « Accès par Internet »)
UNREGISTER_REQUEST = "remote_access-desinscrire"   # dans le dossier d'état : posé par la console, lu par le tunnel
ACCESS_REQUEST = "remote_access-demande.json"      # formulaire de la demande d'accès (menu 4.7, lot R2b)
ACCESS_CODE = "remote_access-code"                 # code de vérification reçu par courriel, tapé dans la console
KEY_FILES = ("station.key", "tls.key", "cert.pem")


def _write_private(path: Path, data: bytes) -> None:
    """Écriture atomique en 0600 (le fichier temporaire est créé avec ces droits, jamais plus larges)."""
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)


class Identity:
    def __init__(self, folder: str | Path, clock=time.time):
        self.folder = Path(folder)
        self.clock = clock
        self._station_key = None
        self._tls_key = None

    # ------------------------------------------------------------------ clés
    def ensure(self) -> None:
        """Crée le dossier et les deux clés au premier démarrage (OSError, ValueError : illisibles)."""
        self.folder.mkdir(parents=True, exist_ok=True)   # dossier lisible (etat.json pour la console) ; clés en 0600
        self.station_key()
        self.tls_key()

    def _key(self, name: str, make):
        from cryptography.hazmat.primitives import serialization
        path = self.folder / name
        if path.exists():
            return serialization.load_pem_private_key(path.read_bytes(), password=None)
        key = make()
        _write_private(path, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                               serialization.NoEncryption()))
        return key

    def station_key(self):
        if self._station_key is None:
            from cryptography.hazmat.primitives.asymmetric import ed25519
            key = self._key("station.key", ed25519.Ed25519PrivateKey.generate)
            if not isinstance(key, ed25519.Ed25519PrivateKey):
                raise ValueError("station.key n'est pas une clé Ed25519")
            self._station_key = key
        return self._station_key

    def tls_key(self):
        if self._tls_key is None:
            from cryptography.hazmat.primitives.asymmetric import ec
            key = self._key("tls.key", lambda: ec.generate_private_key(ec.SECP256R1()))
            if not isinstance(key, ec.EllipticCurvePrivateKey):
                raise ValueError("tls.key n'est pas une clé EC")
            self._tls_key = key
        return self._tls_key

    def public_key(self) -> str:
        from cryptography.hazmat.primitives import serialization

        from .protocol import b64u
        return b64u(self.station_key().public_key().public_bytes(serialization.Encoding.Raw,
                                                                 serialization.PublicFormat.Raw))

    def tls_key_pin(self) -> str:
        """Empreinte SHA-256 de la clé publique TLS (SubjectPublicKeyInfo DER), « AB:CD:… » : épinglée par
        l'application (QR code du menu 4.7, paramètre `pk`, docs/protocole.md § 12). La clé ne change pas quand le
        certificat est renouvelé ; elle n'est jamais envoyée au relais (seule la CSR l'est)."""
        import hashlib

        from cryptography.hazmat.primitives import serialization
        der = self.tls_key().public_key().public_bytes(serialization.Encoding.DER,
                                                       serialization.PublicFormat.SubjectPublicKeyInfo)
        return ":".join(f"{b:02X}" for b in hashlib.sha256(der).digest())

    # ------------------------------------------------------------------ certificat
    def csr(self, ident: str) -> bytes:
        """CSR DER d'un seul nom `<id>.acces.rf-diy.com` (sujet et subjectAltName), § 7."""
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.x509.oid import NameOID
        name = station_name(ident)
        request = (x509.CertificateSigningRequestBuilder()
                   .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
                   .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
                   .sign(self.tls_key(), hashes.SHA256()))
        return request.public_bytes(serialization.Encoding.DER)

    def check_certificate(self, pem: str, ident: str) -> float:
        """Échéance (secondes Unix) d'une chaîne reçue ; ValueError si elle ne convient pas à CETTE station :
        nom, clé publique, dates. Une chaîne refusée n'est jamais écrite."""
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization
        if not isinstance(pem, str) or len(pem) > 64 * 1024:
            raise ValueError("chaîne illisible")
        chain = x509.load_pem_x509_certificates(pem.encode("ascii"))
        leaf = chain[0]
        name = station_name(ident)
        try:
            names = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(
                x509.DNSName)
        except x509.ExtensionNotFound as exc:
            raise ValueError("certificat sans nom") from exc
        if names != [name]:
            raise ValueError("certificat pour un autre nom")
        mine = self.tls_key().public_key().public_bytes(serialization.Encoding.DER,
                                                        serialization.PublicFormat.SubjectPublicKeyInfo)
        theirs = leaf.public_key().public_bytes(serialization.Encoding.DER,
                                                serialization.PublicFormat.SubjectPublicKeyInfo)
        if mine != theirs:
            raise ValueError("certificat pour une autre clé")
        start = _utc(getattr(leaf, "not_valid_before_utc", None) or leaf.not_valid_before)
        end = _utc(getattr(leaf, "not_valid_after_utc", None) or leaf.not_valid_after)
        now = self.clock()
        if not start - 3600 <= now < end:
            raise ValueError("certificat hors de ses dates")
        return end

    def save_certificate(self, pem: str, ident: str) -> float:
        end = self.check_certificate(pem, ident)
        _write_private(self.folder / "cert.pem", pem.encode("ascii"))
        return end

    def certificate_end(self, ident: str | None) -> float | None:
        """Échéance du certificat gardé s'il convient encore à cette station, sinon None."""
        path = self.folder / "cert.pem"
        if not valid_id(ident) or not path.exists():
            return None
        try:
            return self.check_certificate(path.read_text(encoding="ascii"), ident)
        except (OSError, ValueError):
            return None

    def needs_certificate(self, ident: str) -> bool:
        end = self.certificate_end(ident)
        return end is None or end - self.clock() < RENEW_BEFORE_S

    def load_into(self, context: ssl.SSLContext, ident: str) -> bool:
        """Charge le certificat gardé dans le contexte TLS du site du tunnel (nouvelles connexions seulement)."""
        if self.certificate_end(ident) is None:
            return False
        context.load_cert_chain(self.folder / "cert.pem", self.folder / "tls.key")
        return True

    def forget(self) -> None:
        """Après la désinscription : clés et certificat effacés (une nouvelle inscription aura un nouvel identifiant)."""
        for name in KEY_FILES:
            try:
                (self.folder / name).unlink()
            except FileNotFoundError:
                pass
        self._station_key = self._tls_key = None

    def unregister_requested(self) -> bool:
        return (self.folder.parent / UNREGISTER_REQUEST).exists()

    def clear_unregister_request(self) -> None:
        try:
            (self.folder.parent / UNREGISTER_REQUEST).unlink()
        except FileNotFoundError:
            pass

    def _request_file(self, name: str) -> Path:
        return self.folder.parent / name

    def read_request(self) -> dict | None:
        """Formulaire déposé par la console (None : aucun, ou illisible et alors effacé)."""
        path = self._request_file(ACCESS_REQUEST)
        try:
            form = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            self.clear_request()
            return None
        return form if isinstance(form, dict) else None

    def clear_request(self) -> None:
        self._request_file(ACCESS_REQUEST).unlink(missing_ok=True)

    def read_code(self) -> str | None:
        try:
            code = self._request_file(ACCESS_CODE).read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return None
        except OSError:
            return None
        return code[:12]

    def clear_code(self) -> None:
        self._request_file(ACCESS_CODE).unlink(missing_ok=True)

    # ------------------------------------------------------------------ état
    def read_state(self) -> dict:
        try:
            state = json.loads((self.folder / STATE_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return state if isinstance(state, dict) else {}

    def write_state(self, state: dict) -> None:
        data = json.dumps(state, ensure_ascii=False, indent=1).encode("utf-8")
        tmp = self.folder / (STATE_FILE + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, self.folder / STATE_FILE)


def _utc(moment: datetime) -> float:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.timestamp()


def server_context() -> ssl.SSLContext:
    """Contexte TLS du site du tunnel : TLS 1.2 au moins, HTTP/1.1 (la page et l'application)."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.set_alpn_protocols(["http/1.1"])
    return context
