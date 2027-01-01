"""Decide whether the library may be read or written, and keep every path inside it."""

import ctypes
import errno
import fcntl
import hashlib
import os
import shutil
import re
import stat
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

CHUNK = 1024 * 1024
RENAME_NOREPLACE = 1
_libc = ctypes.CDLL(None, use_errno=True)


class LibraryUnavailable(Exception):
    pass


class UnsafePath(Exception):
    pass


class WriterBusy(Exception):
    pass


def checkpoint(name: str) -> None:
    """Called before and after every change on disk. Tests cut the process here."""


@dataclass(frozen=True)
class Mount:
    fs_type: str
    read_only: bool


def find_mount(path: Path) -> Mount | None:
    """Return the mount whose mount point is exactly `path`, or None."""
    found = None
    with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as f:
        for line in f:
            left, right = line.rstrip("\n").split(" - ", 1)
            fields, tail = left.split(" "), right.split(" ")
            point = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), fields[4])
            if point == str(path):  # the last one is on top
                options = fields[5].split(",") + tail[2].split(",")
                found = Mount(tail[0], "ro" in options)
    return found


class Library:
    def __init__(self, root: Path, require_mount: bool = True, what: str = "la biblioteca"):
        self.what = what  # how to call it when something fails
        self.root = Path(os.path.abspath(root))
        self.require_mount = require_mount

    def require_readable(self) -> Mount | None:
        """Never creates the folder: an empty mount point is on the local disk."""
        try:
            mode = self.root.lstat().st_mode
            if not stat.S_ISDIR(mode):
                raise LibraryUnavailable(f"la ruta de {self.what} no es una carpeta")
            with os.scandir(self.root) as entries:
                next(entries, None)  # a dead network mount fails here
        except OSError as err:
            if err.errno == errno.ENOENT:
                raise LibraryUnavailable(f"no se encuentra la carpeta de {self.what.removeprefix('la carpeta de ')}") from err
            raise LibraryUnavailable(f"no se puede leer {self.what} ({err.strerror})") from err
        mount = find_mount(self.root)
        if self.require_mount and mount is None:
            raise LibraryUnavailable(f"{self.what} no está montada")
        return mount

    def require_writable(self) -> Mount | None:
        mount = self.require_readable()
        if mount and mount.read_only or not os.access(self.root, os.W_OK):
            raise LibraryUnavailable(f"{self.what} está en solo lectura")
        return mount

    def resolve(self, rel: str) -> Path:
        """Turn a relative path into an absolute one, rejecting any way out."""
        path = self.root
        for part in split(rel):
            path = path / part
            if path.is_symlink():
                raise UnsafePath(rel)
        return path

    @contextmanager
    def reading(self, rel: str):
        """A path to read a file, checked and opened in one go: nobody can put a link in its place meanwhile."""
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            inside = OpenLibrary(fd).reading(rel)
            try:
                path = inside.__enter__()
            except OSError as err:
                if err.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise UnsafePath(rel) from err
                raise
            try:
                yield path
            finally:
                inside.__exit__(None, None, None)
        finally:
            os.close(fd)

    @contextmanager
    def opened(self):
        """Work inside the folder that is mounted now, even if it is unmounted meanwhile."""
        self.require_writable()
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            # It may have been unmounted between the check and the opening.
            self.require_writable()
            now, held = self.root.stat(), os.fstat(fd)
            if (now.st_dev, now.st_ino) != (held.st_dev, held.st_ino):
                raise LibraryUnavailable(f"{self.what} se ha desmontado")
            yield OpenLibrary(fd)
        finally:
            os.close(fd)


TRASH = "_papelera"  # Music Assistant skips names that begin with an underscore


def split(rel: str) -> list[str]:
    parts = rel.split("/")
    if "\0" in rel or "\\" in rel or any(part in ("", ".", "..") for part in parts):
        raise UnsafePath(rel)
    return parts


def _regular(name: str, fd: int, rel: str) -> int:
    """Open an ordinary file. A pipe would leave the program waiting for ever."""
    source = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    if stat.S_ISREG(os.fstat(source).st_mode):
        return source
    os.close(source)
    raise UnsafePath(rel)


class OpenLibrary:
    """Every operation is relative to the opened folder and never follows links.

    If the share is unmounted half way, these fail instead of writing on the local disk.
    """

    def __init__(self, fd: int):
        self.fd = fd

    @contextmanager
    def _parent(self, rel: str):
        *folders, name = split(rel)
        with self._folder(folders) as fd:
            yield fd, name

    @contextmanager
    def _folder(self, parts: list[str]):
        fd = os.dup(self.fd)
        try:
            for part in parts:
                below = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = below
            yield fd
        finally:
            os.close(fd)

    def list(self, rel: str = "") -> list[str]:
        with self._folder(split(rel) if rel else []) as fd:
            return sorted(os.listdir(fd))

    def exists(self, rel: str) -> bool:
        try:
            with self._parent(rel) as (fd, name):
                os.lstat(name, dir_fd=fd)
            return True
        except (FileNotFoundError, NotADirectoryError):
            return False

    def is_dir(self, rel: str) -> bool:
        try:
            with self._folder(split(rel)):
                return True
        except (FileNotFoundError, NotADirectoryError):
            return False
        except OSError as err:
            if err.errno == errno.ELOOP:
                return False
            raise

    def digest(self, rel: str) -> str:
        with self._parent(rel) as (fd, name):
            source = _regular(name, fd, rel)
        with open(source, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()

    def copy_in(self, source: Path, rel: str) -> None:
        """Create a file. Fails if it exists."""
        checkpoint("copy")
        with self._parent(rel) as (fd, name):
            target = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=fd)
            with open(target, "wb") as out, open(source, "rb") as f:
                while data := f.read(CHUNK):
                    out.write(data)
                    checkpoint("copying")
                out.flush()
                os.fsync(out.fileno())
        checkpoint("copied")

    @contextmanager
    def creating(self, rel: str):
        """A new file to write in. Fails if it exists."""
        checkpoint("copy")
        with self._parent(rel) as (fd, name):
            target = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=fd)
        with open(target, "wb") as out:
            yield out
            checkpoint("copying")
            out.flush()
            os.fsync(out.fileno())
        checkpoint("copied")

    def copy_out(self, rel: str, target: Path) -> None:
        with self._parent(rel) as (fd, name):
            source = _regular(name, fd, rel)
        with open(source, "rb") as f, open(target, "wb") as out:
            while data := f.read(CHUNK):
                out.write(data)
            out.flush()
            os.fsync(out.fileno())

    @contextmanager
    def reading(self, rel: str):
        """A path to read the file that is there now, for code that needs a path."""
        with self._parent(rel) as (fd, name):
            source = _regular(name, fd, rel)
        try:
            yield Path(f"/proc/self/fd/{source}")
        finally:
            os.close(source)

    def stat(self, rel: str) -> os.stat_result:
        with self._parent(rel) as (fd, name):
            return os.lstat(name, dir_fd=fd)

    def copy_mode(self, rel: str, target: str) -> None:
        """Same permissions and owner, where the share allows it."""
        st = self.stat(rel)
        with self._parent(target) as (fd, name):
            try:
                os.chown(name, st.st_uid, st.st_gid, dir_fd=fd, follow_symlinks=False)
            except OSError:
                pass
            try:
                os.chmod(name, stat.S_IMODE(st.st_mode), dir_fd=fd)
            except OSError:
                pass  # network shares decide it themselves

    def replace(self, old: str, new: str) -> None:
        """Take the place of another file in one step: there is always one or the other."""
        checkpoint("replace")
        with self._parent(old) as (old_fd, old_name), self._parent(new) as (new_fd, new_name):
            if not stat.S_ISREG(os.lstat(new_name, dir_fd=new_fd).st_mode):
                raise UnsafePath(new)
            os.rename(old_name, new_name, src_dir_fd=old_fd, dst_dir_fd=new_fd)
            self._sync(new_fd)
        checkpoint("replaced")

    def mkdir(self, rel: str) -> None:
        checkpoint("mkdir")
        with self._parent(rel) as (fd, name):
            os.mkdir(name, 0o755, dir_fd=fd)
        checkpoint("made")

    def rename_new(self, old: str, new: str) -> None:
        """Rename in one step. Fails if `new` exists."""
        checkpoint("rename")
        with self._parent(old) as (old_fd, old_name), self._parent(new) as (new_fd, new_name):
            failed = _libc.renameat2(old_fd, os.fsencode(old_name), new_fd, os.fsencode(new_name),
                                     RENAME_NOREPLACE)
            if failed:
                code = ctypes.get_errno()
                if code not in (errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP):
                    raise OSError(code, os.strerror(code), new)
                # Not supported there. Renaming a folder over one with content always fails, and
                # so does linking a file over another.
                if self.exists(new):
                    raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), new)
                if self.is_dir(old):
                    os.rename(old_name, new_name, src_dir_fd=old_fd, dst_dir_fd=new_fd)
                else:
                    self._link(old_fd, old_name, new_fd, new_name)
            self._sync(new_fd)
        checkpoint("renamed")

    @staticmethod
    def _link(old_fd: int, old_name: str, new_fd: int, new_name: str) -> None:
        try:
            os.link(old_name, new_name, src_dir_fd=old_fd, dst_dir_fd=new_fd, follow_symlinks=False)
        except FileExistsError:
            raise
        except OSError as err:
            if err.errno in (errno.EPERM, errno.ENOSYS, errno.EINVAL, errno.EMLINK):
                raise OSError(errno.EOPNOTSUPP, os.strerror(errno.EOPNOTSUPP)) from err
            raise
        checkpoint("linked")
        os.unlink(old_name, dir_fd=old_fd)

    def unlink(self, rel: str) -> None:
        checkpoint("unlink")
        with self._parent(rel) as (fd, name):
            try:
                os.unlink(name, dir_fd=fd)
            except FileNotFoundError:
                pass
        checkpoint("unlinked")

    def rmdir_if_empty(self, rel: str) -> bool:
        checkpoint("rmdir")
        with self._parent(rel) as (fd, name):
            try:
                os.rmdir(name, dir_fd=fd)
            except FileNotFoundError:
                pass
            except OSError as err:
                if err.errno not in (errno.ENOTEMPTY, errno.EEXIST):
                    raise
                return False
        checkpoint("removed")
        return True

    def remove_from_trash(self, entry: str) -> None:
        """Delete for good. Only what is directly inside the trash."""
        self.remove_tree(TRASH, entry)

    def remove_tree(self, parent: str, entry: str) -> None:
        checkpoint("purge")
        if len(split(entry)) != 1:
            raise UnsafePath(entry)
        try:
            with self._folder(split(parent)) as fd:
                if stat.S_ISDIR(os.lstat(entry, dir_fd=fd).st_mode):
                    shutil.rmtree(entry, dir_fd=fd)  # does not follow links
                else:
                    os.unlink(entry, dir_fd=fd)
        except FileNotFoundError:
            pass
        checkpoint("purged")

    @staticmethod
    def _sync(fd: int) -> None:
        try:
            os.fsync(fd)
        except OSError:
            pass  # some network file systems cannot sync folders


@contextmanager
def writer_lock(data_dir: Path):
    """Allow a single writer. The kernel releases the lock if the process dies."""
    with open(Path(data_dir) / "writer.lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise WriterBusy from None
        yield
