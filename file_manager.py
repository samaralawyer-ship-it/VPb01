#!/usr/bin/env python3
"""CLI: просмотр файлов по размеру, удаление или перемещение в корзину."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def format_size(size: int) -> str:
    """Человекочитаемый размер файла."""
    units = ("Б", "КБ", "МБ", "ГБ", "ТБ")
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            if unit == "Б":
                return f"{int(value)} {unit}"
            return f"{value:.2f} {unit}"
        value /= 1024
    return f"{size} Б"


def collect_files(folder: Path) -> list[tuple[Path, int]]:
    """Рекурсивно собирает все файлы (включая скрытые/системные) с размерами."""
    files: list[tuple[Path, int]] = []
    for root, _dirs, filenames in os.walk(folder, followlinks=False):
        for name in filenames:
            path = Path(root) / name
            try:
                # Не следуем по симлинкам-файлам, чтобы не трогать цели снаружи
                if path.is_symlink():
                    continue
                size = path.stat().st_size
            except OSError as exc:
                print(f"  [пропуск] {path}: {exc}", file=sys.stderr)
                continue
            files.append((path, size))
    files.sort(key=lambda item: item[1], reverse=True)
    return files


def parse_selection(text: str, max_index: int) -> list[int]:
    """
    Разбирает строку вида: 1, 2, 3 | 1-3 | 1, 3-5 | 1, 3-5, 7
    Возвращает отсортированный список уникальных 1-based номеров.
    """
    text = text.strip()
    if not text:
        raise ValueError("Номера не указаны.")

    selected: set[int] = set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            left, right = part.split("-", 1)
            left, right = left.strip(), right.strip()
            if not left.isdigit() or not right.isdigit():
                raise ValueError(f"Неверный диапазон: «{part}»")
            start, end = int(left), int(right)
            if start > end:
                start, end = end, start
            for n in range(start, end + 1):
                if n < 1 or n > max_index:
                    raise ValueError(f"Номер {n} вне диапазона 1–{max_index}.")
                selected.add(n)
        else:
            if not part.isdigit():
                raise ValueError(f"Неверный номер: «{part}»")
            n = int(part)
            if n < 1 or n > max_index:
                raise ValueError(f"Номер {n} вне диапазона 1–{max_index}.")
            selected.add(n)

    if not selected:
        raise ValueError("Номера не указаны.")
    return sorted(selected)


def print_file_list(files: list[tuple[Path, int]], indices: list[int] | None = None) -> None:
    """Печатает нумерованный список. indices — 1-based; None = все файлы."""
    if indices is None:
        items = list(enumerate(files, start=1))
    else:
        items = [(i, files[i - 1]) for i in indices]

    width = len(str(items[-1][0])) if items else 1
    for num, (path, size) in items:
        print(f"  {num:>{width}}. [{format_size(size):>10}]  {path}")


def ask_yes_no(prompt: str) -> bool:
    while True:
        answer = input(prompt).strip().lower()
        if answer in ("да", "д", "yes", "y"):
            return True
        if answer in ("нет", "н", "no", "n"):
            return False
        print("  Введите «да» или «нет».")


def move_to_trash(path: Path) -> None:
    """Перемещает файл в корзину (send2trash) или сообщает, если пакет не установлен."""
    try:
        from send2trash import send2trash
    except ImportError as exc:
        raise RuntimeError(
            "Для перемещения в корзину установите пакет: pip install send2trash"
        ) from exc
    send2trash(str(path))


def delete_permanently(path: Path) -> None:
    path.unlink()


def process_action(
    files: list[tuple[Path, int]],
    indices: list[int],
    action: str,
) -> None:
    """action: 'delete' | 'trash'"""
    label = "удаление" if action == "delete" else "перемещение в корзину"
    verb_done = "Удалён" if action == "delete" else "В корзине"

    print()
    print(f"Выбрано для {label}:")
    print_file_list(files, indices)
    print()

    if not ask_yes_no(f"Подтвердить {label}? (да/нет): "):
        print("Отменено.")
        return

    ok = 0
    for i in indices:
        path, _size = files[i - 1]
        try:
            if not path.exists():
                print(f"  Пропуск (уже нет): {path}")
                continue
            if action == "delete":
                delete_permanently(path)
            else:
                move_to_trash(path)
            print(f"  {verb_done}: {path}")
            ok += 1
        except Exception as exc:  # noqa: BLE001 — показываем ошибку по каждому файлу
            print(f"  Ошибка ({path}): {exc}", file=sys.stderr)

    print()
    print(f"Готово: обработано {ok} из {len(indices)}.")


def ask_indices(files: list[tuple[Path, int]], prompt: str) -> list[int] | None:
    raw = input(prompt).strip()
    if not raw:
        return None
    try:
        return parse_selection(raw, len(files))
    except ValueError as exc:
        print(f"  Ошибка: {exc}")
        return None


def handle_folder(folder: Path) -> None:
    print()
    print(f"Сканирование: {folder}")
    files = collect_files(folder)
    if not files:
        print("Файлов не найдено.")
        return

    total = sum(size for _, size in files)
    print(f"Найдено файлов: {len(files)}, суммарный размер: {format_size(total)}")
    print()
    print_file_list(files)
    print()
    print("Формат номеров: 1, 2, 3  |  1-3  |  1, 3-5, 7  (Enter — пропустить)")
    print()

    delete_indices = ask_indices(
        files,
        "1. Номера файлов для удаления навсегда: ",
    )
    if delete_indices:
        process_action(files, delete_indices, "delete")

    trash_indices = ask_indices(
        files,
        "2. Номера файлов для перемещения в корзину: ",
    )
    if trash_indices:
        # Не трогаем номера, уже выбранные для удаления
        if delete_indices:
            overlap = sorted(set(trash_indices) & set(delete_indices))
            trash_indices = [i for i in trash_indices if i not in set(delete_indices)]
            if overlap:
                print(
                    f"  Пропуск номеров (уже на удаление): "
                    f"{', '.join(map(str, overlap))}"
                )
        if trash_indices:
            process_action(files, trash_indices, "trash")
        else:
            print("Нет файлов для перемещения в корзину.")


def main() -> None:
    print("Менеджер файлов по размеру")
    print("Выход: пустой путь или Ctrl+C")
    print("-" * 40)

    while True:
        try:
            raw = input("\nПуть к папке: ").strip().strip('"').strip("'")
        except (EOFError, KeyboardInterrupt):
            print("\nВыход.")
            break

        if not raw:
            print("Выход.")
            break

        folder = Path(raw).expanduser().resolve()
        if not folder.is_dir():
            print(f"Папка не найдена: {folder}")
            continue

        try:
            handle_folder(folder)
        except KeyboardInterrupt:
            print("\nПрервано. Можно указать другую папку.")
        except Exception as exc:  # noqa: BLE001
            print(f"Ошибка: {exc}", file=sys.stderr)


if __name__ == "__main__":
    main()
