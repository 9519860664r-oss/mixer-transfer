"""Чтение и запись проекта: обычный .flp или .zip, который делает сама FL."""
import os
import shutil
import zipfile
import zlib

from flmix import MixError, Project

EXTS = (".flp", ".zip")


class _Raw(zipfile.ZipInfo):
    """Старые имена (русские в кодировке DOS) пишем обратно теми же байтами."""
    __slots__ = ()

    def _encodeFilenameFlags(self):
        if self.flag_bits & 0x800:
            return self.filename.encode("utf-8"), self.flag_bits
        return self.filename.encode("cp437"), self.flag_bits


def is_zip(path):
    return path.lower().endswith(".zip")


def _entry(z, path):
    fl = [i for i in z.infolist() if i.filename.lower().endswith(".flp") and not i.is_dir()]
    if not fl:
        raise MixError("В этом архиве нет проекта .flp")
    if len(fl) > 1:                       # папка Backup не в счёт, дальше самый свежий
        fl = [i for i in fl if "backup" not in i.filename.lower().split("/")[:-1]] or fl
    return max(fl, key=lambda i: i.date_time)


def load(path):
    if not is_zip(path):
        return Project.load(path)
    try:
        with zipfile.ZipFile(path) as z:
            return Project(z.read(_entry(z, path)))
    except (zipfile.BadZipFile, zlib.error, EOFError):
        raise MixError("Архив повреждён")
    except (RuntimeError, NotImplementedError):
        raise MixError("Архив с паролем или в незнакомом формате: распакуй его сам")


def save_as(source, out, data):
    """Пишет data в новый файл out. Для архива копирует его и подменяет только проект, сэмплы не трогает."""
    tmp = out + ".tmp"
    try:
        if not is_zip(source):
            with open(tmp, "wb") as f:
                f.write(data)
        else:
            shutil.copyfile(source, tmp)
            with zipfile.ZipFile(tmp, "a") as z:
                old = _entry(z, source)
                for i in z.filelist:
                    i.__class__ = _Raw
                new = _Raw(old.filename, old.date_time)
                new.compress_type, new.external_attr = zipfile.ZIP_DEFLATED, old.external_attr
                new.create_system, new.flag_bits = old.create_system, old.flag_bits & 0x800
                z.filelist.remove(old)
                z.NameToInfo.pop(old.filename, None)
                with z.open(new, "w", force_zip64=False) as f:
                    f.write(data)
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
