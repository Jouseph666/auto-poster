"""Keeps the Google key and login in the credential store of Windows. Never prints them."""
import ctypes
import json
from ctypes import wintypes

GENERIC, THIS_LAPTOP, NOT_FOUND = 1, 2, 1168


class Entry(ctypes.Structure):
    """CREDENTIALW, as Windows describes it."""
    _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME), ("BlobSize", wintypes.DWORD),
                ("Blob", ctypes.POINTER(ctypes.c_char)), ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
                ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]


windows = ctypes.WinDLL("advapi32", use_last_error=True)
windows.CredWriteW.argtypes = (ctypes.POINTER(Entry), wintypes.DWORD)
windows.CredReadW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(Entry)))
windows.CredFree.argtypes = (ctypes.c_void_p,)


def save(name: str, secret: dict) -> None:
    data = json.dumps(secret).encode()
    entry = Entry(Type=GENERIC, TargetName=name, UserName="auto-posting", Persist=THIS_LAPTOP,
                  Blob=ctypes.create_string_buffer(data, len(data)), BlobSize=len(data))
    if not windows.CredWriteW(entry, 0):
        raise ctypes.WinError(ctypes.get_last_error())


def load(name: str) -> dict:
    """The stored secret, or nothing."""
    entry = ctypes.POINTER(Entry)()
    if not windows.CredReadW(name, GENERIC, 0, entry):
        if ctypes.get_last_error() == NOT_FOUND:
            return {}
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return json.loads(ctypes.string_at(entry.contents.Blob, entry.contents.BlobSize))
    finally:
        windows.CredFree(entry)
