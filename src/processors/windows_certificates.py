"""Certificates installed in Windows, and signatures made with them.

A smart card (such as a national identity card) or a USB token takes the same path: once its driver is
installed, Windows lists its certificates in the store of the current user. The private key never leaves Windows
or the card. Only the fingerprint to sign goes in, and Windows itself asks for the PIN.

Nothing here uses the network, installs certificates or creates keys. Listing reads only what the store says
about each certificate and never opens a key, so it cannot ask for a PIN.
"""

from __future__ import annotations

import contextlib
import ctypes
import datetime
import hashlib
import os
import sys
from ctypes import wintypes
from typing import Any, Callable, Iterator, Optional

from asn1crypto import algos, x509
from pyhanko.sign.signers import Signer
from pyhanko_certvalidator.registry import SimpleCertificateStore

StoreOpener = Callable[[str], Optional[int]]

# What went wrong, in words for the person. The interface translates each sentence.
MESSAGES = {
    "unsupported": "Los certificados instalados solo se pueden usar en Windows.",
    "missing": "Ese certificado ya no está en Windows. Si está en una tarjeta o token, conéctalo y actualiza la lista.",
    "cancelled": "Se canceló la petición del PIN, así que no se firmó.",
    "wrong_pin": "El PIN no es correcto. No se volvió a intentar, porque la tarjeta se bloquea tras varios errores.",
    "blocked_pin": "El PIN está bloqueado. Desbloquéalo con el programa o la entidad que te dio la tarjeta.",
    "no_card": "No se encuentra la tarjeta o el token. Conéctalo, no lo retires mientras se firma y vuelve a intentarlo.",
    "no_driver": "Windows no puede usar la clave de este certificado. Instala el controlador de la tarjeta o token y vuelve a intentarlo.",
    "no_permission": "Windows no permite usar la clave de este certificado con tu usuario.",
    "not_supported": "El controlador de este certificado no admite el tipo de firma que necesita un PDF (SHA-256).",
    "other": "Windows no pudo firmar con este certificado (código {code}).",
}
_CODES = {
    "cancelled": (0x8010006E, 0x800704C7, 0x80090036, 0x80100002, 1223),
    "wrong_pin": (0x8010006B, 0x8009003F, 0x8010002A, 0x80100070, 86),
    "blocked_pin": (0x8010006C,),
    "no_card": (0x80100069, 0x8010000C, 0x8010002E, 0x80100017, 0x80100068, 0x80100066, 0x80100067, 0x8010001D, 0x8010001E, 0x80100009, 0x80090030, 0x80090035),
    "no_driver": (0x80090019, 0x8009001E, 0x8009001D, 0x80090017, 0x80090016, 0x8009000D, 0x80090011, 0x8009200B, 0x8010000D, 0x8010001C, 0x80100065),
    "no_permission": (0x80090010, 0x80070005, 0x8010006A, 0x80090022, 5),
    "not_supported": (0x80090008, 0x80090029, 0x8009000A, 0x80090002),
}


class CertificateError(RuntimeError):
    """Windows, the card or the person stopped the signature."""

    def __init__(self, kind: str, code: int = 0) -> None:
        super().__init__(MESSAGES[kind].format(code=f"0x{code:08X}"))
        self.kind = kind


def _error(code: int) -> CertificateError:
    code &= 0xFFFFFFFF
    return CertificateError(next((kind for kind, codes in _CODES.items() if code in codes), "other"), code)


# ------------------------------------------------------------------ Windows functions

_CERT_STORE_PROV_SYSTEM = 10
_CURRENT_USER_READ_ONLY = 0x00010000 | 0x00004000 | 0x00008000  # existing store, never written
_CERT_KEY_PROV_INFO_PROP_ID, _CERT_KEY_CONTEXT_PROP_ID = 2, 5
_CERT_NCRYPT_KEY_SPEC = 0xFFFFFFFF
_ACQUIRE_CACHED, _ACQUIRE_WINDOW, _ACQUIRE_PREFER_NCRYPT = 0x1, 0x80, 0x20000
_PAD_PKCS1, _PAD_PSS = 0x2, 0x8
_CALG = {"sha256": 0x800C, "sha384": 0x800D, "sha512": 0x800E}
_HP_HASHVAL = 2


class _CertContext(ctypes.Structure):
    _fields_ = [("encoding", wintypes.DWORD), ("encoded", ctypes.POINTER(ctypes.c_ubyte)), ("size", wintypes.DWORD), ("info", ctypes.c_void_p), ("store", ctypes.c_void_p)]


class _KeyProviderInfo(ctypes.Structure):
    _fields_ = [
        ("container", wintypes.LPWSTR), ("provider", wintypes.LPWSTR), ("kind", wintypes.DWORD), ("flags", wintypes.DWORD),
        ("parameter_count", wintypes.DWORD), ("parameters", ctypes.c_void_p), ("key_spec", wintypes.DWORD),
    ]


class _Pkcs1Padding(ctypes.Structure):
    _fields_ = [("algorithm", wintypes.LPCWSTR)]


class _PssPadding(ctypes.Structure):
    _fields_ = [("algorithm", wintypes.LPCWSTR), ("salt", wintypes.ULONG)]


class _ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD), ("heap", ctypes.c_void_p), ("module", wintypes.DWORD),
        ("threads", wintypes.DWORD), ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD), ("name", wintypes.WCHAR * 260),
    ]


_libraries: Any = None


class _Libraries:
    """Loaded on first use, so that the module can be imported on any system."""

    def __init__(self) -> None:
        pointer, dword, handle = ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t
        context = ctypes.POINTER(_CertContext)
        self.crypt32 = ctypes.WinDLL("crypt32.dll", use_last_error=True)
        self.ncrypt = ctypes.WinDLL("ncrypt.dll")
        self.advapi32 = ctypes.WinDLL("advapi32.dll", use_last_error=True)
        for library, name, result, arguments in (
            (self.crypt32, "CertOpenStore", pointer, (pointer, dword, handle, dword, pointer)),
            (self.crypt32, "CertCloseStore", wintypes.BOOL, (pointer, dword)),
            (self.crypt32, "CertEnumCertificatesInStore", context, (pointer, context)),
            (self.crypt32, "CertDuplicateCertificateContext", context, (context,)),
            (self.crypt32, "CertFreeCertificateContext", wintypes.BOOL, (context,)),
            (self.crypt32, "CertGetCertificateContextProperty", wintypes.BOOL, (context, dword, pointer, ctypes.POINTER(dword))),
            (self.crypt32, "CryptAcquireCertificatePrivateKey", wintypes.BOOL, (context, dword, pointer, ctypes.POINTER(handle), ctypes.POINTER(dword), ctypes.POINTER(wintypes.BOOL))),
            (self.ncrypt, "NCryptSetProperty", ctypes.c_long, (handle, wintypes.LPCWSTR, pointer, dword, dword)),
            (self.ncrypt, "NCryptSignHash", ctypes.c_long, (handle, pointer, ctypes.c_char_p, dword, pointer, dword, ctypes.POINTER(dword), dword)),
            (self.ncrypt, "NCryptFreeObject", ctypes.c_long, (handle,)),
            (self.advapi32, "CryptCreateHash", wintypes.BOOL, (handle, dword, handle, dword, ctypes.POINTER(handle))),
            (self.advapi32, "CryptSetHashParam", wintypes.BOOL, (handle, dword, ctypes.c_char_p, dword)),
            (self.advapi32, "CryptSignHashW", wintypes.BOOL, (handle, dword, wintypes.LPCWSTR, dword, pointer, ctypes.POINTER(dword))),
            (self.advapi32, "CryptDestroyHash", wintypes.BOOL, (handle,)),
            (self.advapi32, "CryptReleaseContext", wintypes.BOOL, (handle, dword)),
        ):
            function = getattr(library, name)
            function.restype, function.argtypes = result, arguments


def _api() -> _Libraries:
    global _libraries
    if sys.platform != "win32":
        raise CertificateError("unsupported")
    if _libraries is None:
        _libraries = _Libraries()
    return _libraries


def open_store(name: str) -> int | None:
    """A store of the current user, read only. None when it does not exist."""
    location = ctypes.create_unicode_buffer(name)
    return _api().crypt32.CertOpenStore(_CERT_STORE_PROV_SYSTEM, 0, 0, _CURRENT_USER_READ_ONLY, location)


@contextlib.contextmanager
def _contexts(name: str, opener: StoreOpener | None) -> Iterator[Iterator[Any]]:
    """The certificates of a store. Each one is valid until the next is asked for."""
    crypt32 = _api().crypt32
    store = (opener or open_store)(name)
    current = None

    def walk() -> Iterator[Any]:
        nonlocal current
        while store:
            # Windows releases the previous context by itself, also when there are no more.
            previous, current = current, None
            current = crypt32.CertEnumCertificatesInStore(store, previous)
            if not current:
                current = None
                return
            yield current

    try:
        yield walk()
    finally:
        if current:
            crypt32.CertFreeCertificateContext(current)
        if store:
            crypt32.CertCloseStore(store, 0)


def _encoded(context: Any) -> bytes:
    return ctypes.string_at(context.contents.encoded, context.contents.size)


def _property(context: Any, identifier: int) -> Any:
    """Something the store remembers about a certificate. Reading it does not open the key."""
    crypt32, size = _api().crypt32, wintypes.DWORD()
    if not crypt32.CertGetCertificateContextProperty(context, identifier, None, ctypes.byref(size)) or not size.value:
        return None
    data = ctypes.create_string_buffer(size.value)
    return data if crypt32.CertGetCertificateContextProperty(context, identifier, data, ctypes.byref(size)) else None


# ------------------------------------------------------------------ Listing

_CARD_PROVIDERS = ("smart card", "smartcard", "token", "minidriver")
# Purposes that only identify a person or a computer when connecting to somewhere.
_IDENTIFICATION = {"client_auth", "server_auth", "microsoft_smart_card_logon", "pkinit_kpclientauth", "1.3.6.1.4.1.311.20.2.2"}
_PURPOSE_ORDER = {"signature": 0, "general": 1, "authentication": 2}


def _name(name: x509.Name) -> str:
    values = name.native
    for key in ("common_name", "organization_name", "email_address"):
        value = values.get(key)
        if value:
            return str(value[0] if isinstance(value, list) else value)
    return name.human_friendly


def purpose_of(certificate: x509.Certificate) -> str | None:
    """What the certificate says it is for. None when it is not for signing documents at all.

    An identity card usually carries two certificates with the same name: one to sign, which commits the person
    to the content (non repudiation), and another that only proves who is connecting.
    """
    usage = certificate.key_usage_value.native if certificate.key_usage_value is not None else None
    if usage is not None and not usage & {"digital_signature", "non_repudiation"}:
        return None
    if certificate.ca or certificate.public_key.algorithm not in {"rsa", "rsassa_pss", "ec"}:
        return None
    if usage and "non_repudiation" in usage:
        return "signature"
    extended = certificate.extended_key_usage_value
    if extended is not None and set(extended.native) <= _IDENTIFICATION:
        return "authentication"
    return "general"


def _key_place(provider: str | None) -> str:
    """From the name of the driver. Asking the driver itself could wake the card and prompt for it."""
    name = (provider or "").lower()
    if any(word in name for word in _CARD_PROVIDERS):
        return "card"
    return "computer" if name.startswith("microsoft ") else "unknown"


def _describe(encoded: bytes, provider: str | None, now: datetime.datetime) -> dict[str, Any] | None:
    certificate = x509.Certificate.load(encoded)
    purpose = purpose_of(certificate)
    if purpose is None:
        return None
    start, end = certificate.not_valid_before, certificate.not_valid_after
    return {
        "id": hashlib.sha256(encoded).hexdigest(),
        "name": _name(certificate.subject),
        "issuer": _name(certificate.issuer),
        "valid_from": start.isoformat(),
        "valid_to": end.isoformat(),
        "status": "expired" if now > end else "not_yet_valid" if now < start else "valid",
        "purpose": purpose,
        "key_usage": sorted(certificate.key_usage_value.native) if certificate.key_usage_value is not None else [],
        "key_place": _key_place(provider),
    }


def list_certificates(opener: StoreOpener | None = None) -> dict[str, Any]:
    """Certificates of the current user that have a private key and can sign, the best candidates first."""
    if sys.platform != "win32":
        return {"available": False, "reason": MESSAGES["unsupported"], "certificates": []}
    now = datetime.datetime.now(datetime.timezone.utc)
    found: dict[str, dict[str, Any]] = {}
    with _contexts("MY", opener) as contexts:
        for context in contexts:
            information = _property(context, _CERT_KEY_PROV_INFO_PROP_ID)
            if information is None and _property(context, _CERT_KEY_CONTEXT_PROP_ID) is None:
                continue
            provider = ctypes.cast(information, ctypes.POINTER(_KeyProviderInfo)).contents.provider if information is not None else None
            try:
                details = _describe(_encoded(context), provider, now)
            except Exception:  # noqa: BLE001 - one certificate that cannot be read must not hide the others
                continue
            if details:
                found[details["id"]] = details
    order = lambda item: (item["status"] != "valid", _PURPOSE_ORDER[item["purpose"]], item["name"].casefold(), item["valid_to"])
    return {"available": True, "reason": None, "certificates": sorted(found.values(), key=order)}


# ------------------------------------------------------------------ Signing


def _chain(certificate: x509.Certificate, opener: StoreOpener | None) -> list[x509.Certificate]:
    """Intermediate authorities already installed in Windows. Missing ones are not downloaded."""
    known: list[x509.Certificate] = []
    for name in ("MY", "CA", "ROOT"):
        with _contexts(name, opener) as contexts:
            for context in contexts:
                try:
                    candidate = x509.Certificate.load(_encoded(context))
                    if candidate.ca and candidate.self_signed == "no":
                        known.append(candidate)
                except Exception:  # noqa: BLE001 - other people's certificates may be damaged
                    continue
    chain: list[x509.Certificate] = []
    current = certificate
    while len(chain) < 8:
        wanted = current.authority_key_identifier
        issuer = next((
            item for item in known
            if item.subject == current.issuer and (not wanted or not item.key_identifier or item.key_identifier == wanted) and item not in chain
        ), None)
        if issuer is None:
            return chain
        chain.append(issuer)
        current = issuer
    return chain


class WindowsSigner(Signer):
    """pyHanko signer whose signatures are made by Windows. Close it to release the key."""

    def __init__(self, context: Any, chain: list[x509.Certificate], prefer_pss: bool = False, window: Callable[[], int] | None = None) -> None:
        certificate = x509.Certificate.load(_encoded(context))
        registry = SimpleCertificateStore()
        registry.register_multiple([certificate, *chain])
        super().__init__(signing_cert=certificate, cert_registry=registry, prefer_pss=prefer_pss or certificate.public_key.algorithm == "rsassa_pss")
        from cryptography.hazmat.primitives.serialization import load_der_public_key

        self._elliptic = certificate.public_key.algorithm == "ec"
        self._key_bytes = (load_der_public_key(certificate.public_key.dump()).key_size + 7) // 8
        self._context = _api().crypt32.CertDuplicateCertificateContext(context)
        self._window = window or application_window
        self._key: tuple[int, int, bool] | None = None
        self._stopped: CertificateError | None = None

    def close(self) -> None:
        key, self._key = self._key, None
        if key and key[2]:
            if key[1] == _CERT_NCRYPT_KEY_SPEC:
                _api().ncrypt.NCryptFreeObject(key[0])
            else:
                _api().advapi32.CryptReleaseContext(key[0], 0)
        context, self._context = self._context, None
        if context:
            _api().crypt32.CertFreeCertificateContext(context)

    def __enter__(self) -> "WindowsSigner":
        return self

    def __exit__(self, *_details: Any) -> None:
        self.close()

    def get_signature_mechanism_for_digest(self, digest_algorithm: str | None) -> algos.SignedDigestAlgorithm:
        if not self.prefer_pss or self._elliptic:
            return super().get_signature_mechanism_for_digest(digest_algorithm)
        digest = {"algorithm": digest_algorithm or "sha256"}
        # A salt as long as the fingerprint is what cards support.
        return algos.SignedDigestAlgorithm({"algorithm": "rsassa_pss", "parameters": algos.RSASSAPSSParams({
            "hash_algorithm": digest, "mask_gen_algorithm": {"algorithm": "mgf1", "parameters": digest}, "salt_length": hashlib.new(digest["algorithm"]).digest_size,
        })})

    async def async_sign_raw(self, data: bytes, digest_algorithm: str, dry_run: bool = False) -> bytes:
        if dry_run:
            # Only the length matters. The key is not touched, so there is no PIN yet.
            return bytes(2 * self._key_bytes + 16 if self._elliptic else self._key_bytes)
        if self._stopped:
            # Trying again with the next document could ask for a refused PIN many times, or block the card.
            raise self._stopped
        try:
            return self._sign(hashlib.new(digest_algorithm, data).digest(), digest_algorithm)
        except CertificateError as exc:
            self._stopped = exc
            raise

    def _acquire(self) -> tuple[int, int, bool]:
        if self._context is None:
            raise ValueError("The signer is already closed.")
        if self._key is None:
            key, kind, owned = ctypes.c_size_t(), wintypes.DWORD(), wintypes.BOOL()
            flags, window = _ACQUIRE_PREFER_NCRYPT, ctypes.c_void_p(self._window() or None)
            if window:
                flags |= _ACQUIRE_WINDOW
            if _property(self._context, _CERT_KEY_CONTEXT_PROP_ID) is not None:
                # The key is already open in memory, tied to the certificate: there is no driver to look for.
                flags |= _ACQUIRE_CACHED
            if not _api().crypt32.CryptAcquireCertificatePrivateKey(self._context, flags, ctypes.byref(window) if window else None, ctypes.byref(key), ctypes.byref(kind), ctypes.byref(owned)):
                raise _error(ctypes.get_last_error())
            self._key = (key.value, kind.value, bool(owned.value))
            if window and kind.value == _CERT_NCRYPT_KEY_SPEC:
                # The PIN is usually asked for when signing. Without this, its window could open behind the app.
                _api().ncrypt.NCryptSetProperty(key, "HWND Handle", ctypes.byref(window), ctypes.sizeof(window), 0)
        return self._key

    def _sign(self, digest: bytes, algorithm: str) -> bytes:
        key, kind, _ = self._acquire()
        if kind != _CERT_NCRYPT_KEY_SPEC:
            if self._elliptic or self.prefer_pss:
                raise CertificateError("not_supported")
            return _sign_legacy(key, kind, digest, algorithm, self._key_bytes)
        padding: Any = None
        flags = 0
        if not self._elliptic:
            name = algorithm.upper()
            padding, flags = (_PssPadding(name, len(digest)), _PAD_PSS) if self.prefer_pss else (_Pkcs1Padding(name), _PAD_PKCS1)
        # The size is known, so the card is asked only once.
        size = wintypes.DWORD(2 * self._key_bytes if self._elliptic else self._key_bytes)
        signature = ctypes.create_string_buffer(size.value)
        status = _api().ncrypt.NCryptSignHash(key, ctypes.byref(padding) if padding else None, digest, len(digest), signature, size.value, ctypes.byref(size), flags)
        if status:
            raise _error(status)
        raw = signature.raw[: size.value]
        return algos.DSASignature.from_p1363(raw).dump() if self._elliptic else raw


def _sign_legacy(provider: int, key_spec: int, digest: bytes, algorithm: str, length: int) -> bytes:
    """Signature through CryptoAPI, for the drivers of older cards that offer nothing newer."""
    advapi32 = _api().advapi32
    if algorithm not in _CALG:
        raise CertificateError("not_supported")
    handle = ctypes.c_size_t()
    if not advapi32.CryptCreateHash(provider, _CALG[algorithm], 0, 0, ctypes.byref(handle)):
        raise _error(ctypes.get_last_error())
    try:
        size = wintypes.DWORD(length)
        signature = ctypes.create_string_buffer(length)
        if not advapi32.CryptSetHashParam(handle, _HP_HASHVAL, digest, 0) or not advapi32.CryptSignHashW(handle, key_spec, None, 0, signature, ctypes.byref(size)):
            raise _error(ctypes.get_last_error())
        # CryptoAPI writes numbers starting with the lowest byte.
        return signature.raw[: size.value][::-1]
    finally:
        advapi32.CryptDestroyHash(handle)


def load_signer(fingerprint: str, opener: StoreOpener | None = None, prefer_pss: bool = False, window: Callable[[], int] | None = None) -> WindowsSigner:
    """Signer for the certificate with that SHA-256 fingerprint. The key is not opened until something is signed."""
    wanted = fingerprint.strip().lower()
    _api()
    with _contexts("MY", opener) as contexts:
        for context in contexts:
            encoded = _encoded(context)
            if hashlib.sha256(encoded).hexdigest() == wanted:
                return WindowsSigner(context, _chain(x509.Certificate.load(encoded), opener), prefer_pss, window)
    raise CertificateError("missing")


# ------------------------------------------------------------------ Window that owns the PIN dialog


def _ancestors(kernel32: Any, limit: int = 3) -> list[int]:
    """Programs that started this one, the closest first, without reaching the desktop."""
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    kernel32.Process32FirstW.argtypes = kernel32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_ProcessEntry))
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)
    if snapshot in (None, ctypes.c_void_p(-1).value):
        return []
    processes: dict[int, tuple[int, str]] = {}
    try:
        entry = _ProcessEntry(size=ctypes.sizeof(_ProcessEntry))
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            processes[entry.pid] = (entry.parent, entry.name.lower())
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    found: list[int] = []
    pid = os.getpid()
    while len(found) < limit:
        pid = processes.get(pid, (0, ""))[0]
        if pid not in processes or processes[pid][1] == "explorer.exe" or pid in found:
            break
        found.append(pid)
    return found


def application_window() -> int:
    """Visible window of the app that started the engine, or 0 when there is none."""
    try:
        user32 = ctypes.WinDLL("user32.dll")
        ancestors = _ancestors(ctypes.WinDLL("kernel32.dll"))
        visitor = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
        user32.GetWindow.restype, user32.GetWindow.argtypes = wintypes.HWND, (wintypes.HWND, wintypes.UINT)
        user32.IsWindowVisible.argtypes = user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
        user32.EnumWindows.argtypes = (visitor, wintypes.LPARAM)
        windows: dict[int, int] = {}

        def visit(window: int, _parameter: int) -> bool:
            owner = wintypes.DWORD()
            user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
            if owner.value in ancestors and user32.IsWindowVisible(window) and user32.GetWindowTextLengthW(window) and not user32.GetWindow(window, 4):
                windows.setdefault(owner.value, window)
            return True

        user32.EnumWindows(visitor(visit), 0)
        return next((windows[pid] for pid in ancestors if pid in windows), 0)
    except (OSError, AttributeError):
        return 0
