import argparse
import logging
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Optional, Sequence
try:
    from tkinter import Tk, filedialog, StringVar, OptionMenu, Toplevel
    from tkinter.ttk import Style, Label, Entry, Button, Progressbar
    _tk_available = True
except Exception:
    # 允许在无 tkinter 环境下导入本模块（如服务器/CI）
    Tk = filedialog = StringVar = OptionMenu = Toplevel = None
    Style = Label = Entry = Button = Progressbar = None
    _tk_available = False
from concurrent.futures import ThreadPoolExecutor
from threading import Thread, Lock
from translators import TranslationError, Translator, get_translator

language_map = {
    'Arabic': 'AR',
    'Bulgarian': 'BG',
    'Czech': 'CS',
    'Danish': 'DA',
    'German': 'DE',
    'Greek': 'EL',
    'English': 'EN',
    'Spanish': 'ES',
    'Estonian': 'ET',
    'Finnish': 'FI',
    'Chinese (simplified)': 'ZH'
}

_TAG_PATTERN = re.compile(r'<[^>]+>')
_PLACEHOLDER_PATTERN = re.compile(r'\{TAG(\d+)\}')

logging.basicConfig(level=logging.WARNING)

_translation_cache = {}
_cache_lock = Lock()

DEFAULT_TRANSLATOR = get_translator()

_language_aliases = {
    **{name.lower(): code for name, code in language_map.items()},
    **{code.lower(): code for code in language_map.values()},
}


def _coerce_language(value: str) -> str:
    try:
        return _language_aliases[value.lower()]
    except KeyError as exc:  # pragma: no cover - defensive programming
        raise ValueError(
            f"不支持的语言 '{value}'，可选值: {', '.join(sorted(set(language_map) | set(language_map.values())))}"
        ) from exc


def _language_argument(value: str) -> str:
    try:
        return _coerce_language(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc))

def preserve_tags(text):
    tags = []
    parts = []
    last = 0
    for m in _TAG_PATTERN.finditer(text):
        start, end = m.span()
        if start > last:
            parts.append(text[last:start])
        parts.append(f"{{TAG{len(tags)}}}")
        tags.append(m.group(0))
        last = end
    if last < len(text):
        parts.append(text[last:])
    return "".join(parts), tags

def restore_tags(text_with_placeholders, tags):
    def _replacer(m):
        idx = int(m.group(1))
        return tags[idx] if 0 <= idx < len(tags) else m.group(0)
    return _PLACEHOLDER_PATTERN.sub(_replacer, text_with_placeholders)

def _cache_key(translator: Translator, text: str, source_lang: str, target_lang: str):
    return (translator.__class__.__name__, source_lang, target_lang, text)


def translate_with_cache(
    translator: Translator,
    text: str,
    source_lang: str,
    target_lang: str,
    *,
    max_retries: int = 5,
    retry_delay: float = 1.0,
):
    key = _cache_key(translator, text, source_lang, target_lang)
    with _cache_lock:
        cached = _translation_cache.get(key)
    if cached is not None:
        return cached

    last_error: Optional[TranslationError] = None
    for attempt in range(1, max_retries + 1):
        try:
            result = translator.translate(text, source_lang, target_lang)
        except TranslationError as exc:
            last_error = exc
            logging.warning(
                "翻译失败 (尝试 %s/%s): %s", attempt, max_retries, exc
            )
        except Exception as exc:  # pragma: no cover - defensive programming
            last_error = TranslationError(str(exc))
            logging.warning(
                "翻译发生未知异常 (尝试 %s/%s): %s", attempt, max_retries, exc
            )
        else:
            with _cache_lock:
                _translation_cache[key] = result
            return result
        time.sleep(retry_delay)

    if last_error is not None:
        logging.error("翻译失败，已超过最大重试次数: %s", last_error)
    return None


def translate_xml_file(
    file_path, source_lang, target_lang, translator: Optional[Translator] = None
):
    translator = translator or DEFAULT_TRANSLATOR
    tree = ET.parse(file_path)
    root = tree.getroot()

    text_nodes = [node for node in root.iter() if node.text and not node.text.isspace()]
    total_nodes = len(text_nodes)

    if not _tk_available:
        # 无 GUI 环境下跳过进度窗口
        progress_window = None
        class _DummyProgress:
            def __init__(self):
                self.value = 0

            def __setitem__(self, key, value):
                if key == 'value':
                    self.value = value

            def __getitem__(self, key):
                if key == 'value':
                    return self.value
                raise KeyError(key)

        progress_var = type('DummyVar', (), {'set': lambda *a, **k: None})()
        progress_bar = _DummyProgress()
    else:
        progress_window = Toplevel()
        progress_window.title('翻译进度')
        progress_var = StringVar(progress_window, '0%')
        progress_label = Label(progress_window, textvariable=progress_var)
        progress_label.pack()
        progress_bar = Progressbar(progress_window, orient='horizontal', length=300, mode='determinate', maximum=total_nodes)
        progress_bar.pack(pady=10)
        progress_window.update()

    def translate_node(node):
        if node.text:
            preserved_text, tags = preserve_tags(node.text)
            translated_text = translate_with_cache(
                translator, preserved_text, source_lang, target_lang
            )
            if translated_text is not None:
                node.text = restore_tags(translated_text, tags)
            progress_bar['value'] += 1
            progress_var.set(f'翻译进度: {progress_bar["value"]}/{total_nodes} ({(progress_bar["value"]/total_nodes)*100:.2f}%)')
            if _tk_available:
                progress_window.update_idletasks()

    with ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 4) * 2)) as executor:
        futures = [executor.submit(translate_node, node) for node in text_nodes]
        for future in futures:
            future.result()

    new_file_path = Path(file_path).with_name(f"{Path(file_path).stem}_{target_lang}.xml")
    tree.write(new_file_path, encoding='utf-8', xml_declaration=True)

    if _tk_available:
        progress_window.destroy()
    return new_file_path

class TranslationGUI:
    def __init__(self, master):
        self.master = master
        self.master.title('XML翻译器')

        self.style = Style()
        self.style.theme_use('clam')
        self.style.configure('TLabel', font=('Arial', 12), background='white')
        self.style.configure('TEntry', font=('Arial', 12))
        self.style.configure('TButton', font=('Arial', 12), background='lightblue')

        self.label_file_path = Label(master, text='XML文件路径:', style='TLabel')
        self.label_file_path.grid(row=0, column=0, padx=10, pady=10)
        self.entry_file_path = Entry(master, style='TEntry')
        self.entry_file_path.grid(row=0, column=1, padx=10, pady=10)
        self.button_browse = Button(master, text='浏览', command=self.browse_file, style='TButton')
        self.button_browse.grid(row=0, column=2, padx=10, pady=10)

        self.source_lang_var = StringVar(master)
        self.source_lang_var.set('English')
        self.option_menu_source_lang = OptionMenu(master, self.source_lang_var, *language_map.keys())
        self.option_menu_source_lang.grid(row=1, column=1, padx=10, pady=10)

        self.target_lang_var = StringVar(master)
        self.target_lang_var.set('Chinese (simplified)')
        self.option_menu_target_lang = OptionMenu(master, self.target_lang_var, *language_map.keys())
        self.option_menu_target_lang.grid(row=2, column=1, padx=10, pady=10)

        self.button_translate = Button(master, text='翻译', command=self.start_translation_thread, style='TButton')
        self.button_translate.grid(row=3, column=1, padx=10, pady=10)

        self.label_result = Label(master, text='', style='TLabel')
        self.label_result.grid(row=4, column=0, columnspan=3, padx=10, pady=10)
    
    def browse_file(self):
        file_path = filedialog.askopenfilename()
        self.entry_file_path.delete(0, 'end')
        self.entry_file_path.insert(0, file_path)

    def start_translation_thread(self):
        translation_thread = Thread(target=self.translate)
        translation_thread.start()

    def translate(self):
        file_path = self.entry_file_path.get()
        source_lang = language_map[self.source_lang_var.get()]  
        target_lang = language_map[self.target_lang_var.get()]  
        try:
            translated_file_path = translate_xml_file(file_path, source_lang, target_lang)
            self.label_result.config(text=f'翻译后的XML文件已保存为 {translated_file_path}')
        except Exception as e:
            self.label_result.config(text=str(e))

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='XML 文件翻译器')
    parser.add_argument(
        '--file',
        dest='file_path',
        help='需要翻译的 XML 文件路径',
    )
    parser.add_argument(
        '--source-lang',
        type=_language_argument,
        help='源语言（可使用语言名称或代码）',
    )
    parser.add_argument(
        '--target-lang',
        type=_language_argument,
        help='目标语言（可使用语言名称或代码）',
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.file_path:
        if not args.target_lang:
            parser.error('使用命令行模式时必须通过 --target-lang 指定目标语言')
        if not args.source_lang:
            parser.error('使用命令行模式时必须通过 --source-lang 指定源语言')
        try:
            result = translate_xml_file(args.file_path, args.source_lang, args.target_lang)
        except FileNotFoundError:
            parser.error(f"未找到文件: {args.file_path}")
        except ET.ParseError as exc:
            parser.error(f"解析 XML 失败: {exc}")
        except Exception as exc:  # pragma: no cover - defensive programming
            logging.exception('翻译过程中发生异常')
            print(f"翻译过程中发生异常: {exc}", file=sys.stderr)
            return 1
        else:
            print(f'翻译完成，结果已保存为: {result}')
            return 0

    if not _tk_available:
        print('当前环境不支持 Tkinter GUI，请使用命令行参数 --file、--source-lang 与 --target-lang 运行。')
        return 1

    root = Tk()
    gui = TranslationGUI(root)
    root.mainloop()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
