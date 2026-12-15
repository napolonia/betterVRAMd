"""Windows Credential Manager adapter using the native Cred* APIs."""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from .credentials import CredentialStatus, PluginCredentialError

_CRED_TYPE_GENERIC = 1
_CRED_PERSIST_LOCAL_MACHINE = 2
_ERROR_NOT_FOUND = 1168
_SERVICE = "betterVRAMd"


class _CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


class WindowsCredentialBackend:
    provider = "windows-credential-manager"

    def __init__(self) -> None:
        if __import__("os").name != "nt":
            raise PluginCredentialError("secure_store_unsupported", "Windows Credential Manager is unavailable.")
        self._api = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
        self._api.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIALW), wintypes.DWORD]
        self._api.CredWriteW.restype = wintypes.BOOL
        self._api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(_CREDENTIALW))]
        self._api.CredReadW.restype = wintypes.BOOL
        self._api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        self._api.CredDeleteW.restype = wintypes.BOOL
        self._api.CredEnumerateW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(ctypes.POINTER(ctypes.POINTER(_CREDENTIALW)))]
        self._api.CredEnumerateW.restype = wintypes.BOOL
        self._api.CredFree.argtypes = [ctypes.c_void_p]
        self._api.CredFree.restype = None

    @staticmethod
    def _target(plugin_id: str, reference: str) -> str:
        return f"{_SERVICE}/plugin/{plugin_id}/{reference}"

    def status(self) -> CredentialStatus:
        count = wintypes.DWORD()
        credentials = ctypes.POINTER(ctypes.POINTER(_CREDENTIALW))()
        if self._api.CredEnumerateW(f"{_SERVICE}/*", 0, ctypes.byref(count), ctypes.byref(credentials)):
            if credentials:
                self._api.CredFree(credentials)
            return CredentialStatus(True, self.provider, "available", "Windows Credential Manager is available.")
        code = ctypes.get_last_error()
        if code == _ERROR_NOT_FOUND:
            return CredentialStatus(True, self.provider, "available", "Windows Credential Manager is available.")
        return CredentialStatus(False, self.provider, "unavailable", "Windows Credential Manager is unavailable.")

    def store(self, plugin_id: str, reference: str, label: str, secret: bytes) -> None:
        blob = (ctypes.c_ubyte * len(secret)).from_buffer_copy(secret)
        credential = _CREDENTIALW()
        credential.Type = _CRED_TYPE_GENERIC
        credential.TargetName = self._target(plugin_id, reference)
        credential.Comment = label
        credential.CredentialBlobSize = len(secret)
        credential.CredentialBlob = ctypes.cast(blob, ctypes.POINTER(ctypes.c_ubyte))
        credential.Persist = _CRED_PERSIST_LOCAL_MACHINE
        credential.UserName = plugin_id
        try:
            if not self._api.CredWriteW(ctypes.byref(credential), 0):
                code = ctypes.get_last_error()
                raise PluginCredentialError("secure_store_operation_failed", f"Windows Credential Manager write failed (error {code}).")
        finally:
            ctypes.memset(blob, 0, len(secret))

    def retrieve(self, plugin_id: str, reference: str) -> bytes:
        pointer = ctypes.POINTER(_CREDENTIALW)()
        if not self._api.CredReadW(self._target(plugin_id, reference), _CRED_TYPE_GENERIC, 0, ctypes.byref(pointer)):
            code = ctypes.get_last_error()
            if code == _ERROR_NOT_FOUND:
                raise PluginCredentialError("credential_not_found", "Credential reference was not found.")
            raise PluginCredentialError("secure_store_operation_failed", f"Windows Credential Manager read failed (error {code}).")
        try:
            credential = pointer.contents
            if credential.CredentialBlobSize > 2500:
                raise PluginCredentialError("invalid_secure_store_data", "Stored credential exceeds the supported size.")
            return ctypes.string_at(credential.CredentialBlob, credential.CredentialBlobSize)
        finally:
            self._api.CredFree(pointer)

    def delete_plugin(self, plugin_id: str) -> int:
        prefix = f"{_SERVICE}/plugin/{plugin_id}/"
        count = wintypes.DWORD()
        credentials = ctypes.POINTER(ctypes.POINTER(_CREDENTIALW))()
        if not self._api.CredEnumerateW(prefix + "*", 0, ctypes.byref(count), ctypes.byref(credentials)):
            code = ctypes.get_last_error()
            if code == _ERROR_NOT_FOUND:
                return 0
            raise PluginCredentialError("secure_store_operation_failed", f"Windows Credential Manager enumeration failed (error {code}).")
        deleted = 0
        try:
            for index in range(count.value):
                credential = credentials[index].contents
                target = credential.TargetName
                if credential.Type == _CRED_TYPE_GENERIC and isinstance(target, str) and target.startswith(prefix) and target[len(prefix):]:
                    if self._api.CredDeleteW(target, _CRED_TYPE_GENERIC, 0):
                        deleted += 1
                    else:
                        code = ctypes.get_last_error()
                        if code != _ERROR_NOT_FOUND:
                            raise PluginCredentialError("secure_store_operation_failed", f"Windows Credential Manager delete failed (error {code}).")
        finally:
            self._api.CredFree(credentials)
        return deleted

    def delete(self, plugin_id: str, reference: str) -> bool:
        if self._api.CredDeleteW(self._target(plugin_id, reference), _CRED_TYPE_GENERIC, 0):
            return True
        code = ctypes.get_last_error()
        if code == _ERROR_NOT_FOUND:
            return False
        raise PluginCredentialError("secure_store_operation_failed", f"Windows Credential Manager delete failed (error {code}).")
