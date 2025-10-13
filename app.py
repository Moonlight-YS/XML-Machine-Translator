import json
import logging
import os
import requests
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from itertools import cycle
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
from requests.adapters import HTTPAdapter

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

endpoints = [
    'https://api.deeplx.org/translate',
    'https://deeplxpro.vercel.app/translate',
    'https://deeplx.llleman.com/translate',
    'https://deeplx.papercar.top/translate',
    'https://dlx.bitjss.com/translate',
    'https://deeplx.ychinfo.com/translate',
    'https://free-deepl.speedcow.top/translate',
    'https://deepx.dumpit.top/translate',
    'https://deepl.wuyongx.uk/translate',
    'https://deeplx.he-sb.top/translate',
    'https://deepl.aimoyu.tech/translate',
    'https://deepl.tr1ck.cn/translate',
    'https://translate.dftianyi.com/translate',
]

endpoints_cycle = cycle(endpoints)
_endpoints_cycle_lock = Lock()

# 预编译正则，避免重复编译开销
_TAG_PATTERN = re.compile(r'<[^>]+>')
_PLACEHOLDER_PATTERN = re.compile(r'\{TAG(\d+)\}')

# 复用 HTTP 连接，降低 TLS/握手开销
_session = requests.Session()
_http_adapter = HTTPAdapter(pool_connections=20, pool_maxsize=20)
_session.mount('https://', _http_adapter)
_session.mount('http://', _http_adapter)

logging.basicConfig(level=logging.WARNING)

_translation_cache = {}
_cache_lock = Lock()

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

    
def translate_text(text, source_lang, target_lang, max_retries=5):
    headers = {'Content-Type': 'application/json'}
    payload = {
        'text': text,
        'source_lang': source_lang,
        'target_lang': target_lang,
    }
    for _ in range(max_retries):
        with _endpoints_cycle_lock:
            url = next(endpoints_cycle)
        try:
            resp = _session.post(url, json=payload, headers=headers, timeout=(5, 20))
            if resp.ok:
                try:
                    data = resp.json()
                except ValueError:
                    logging.warning(f'JSON 解析失败: {url} -> {resp.text[:200]}')
                    data = None
                if isinstance(data, dict) and isinstance(data.get('data'), str):
                    return data['data']
                logging.warning(f'响应结构异常: {url} -> {str(data)[:200]}')
            else:
                logging.warning(f'HTTP {resp.status_code}: {url} -> {resp.text[:200]}')
        except requests.exceptions.RequestException as e:
            logging.warning(f'请求异常 {url}: {e}')
        time.sleep(1)
    return None


def translate_xml_file(file_path, source_lang, target_lang):
    tree = ET.parse(file_path)
    root = tree.getroot()

    text_nodes = [node for node in root.iter() if node.text and not node.text.isspace()]
    total_nodes = len(text_nodes)

    if not _tk_available:
        # 无 GUI 环境下跳过进度窗口
        progress_window = None
        progress_var = None
        progress_bar = type('Dummy', (), {'__setitem__': lambda *a, **k: None})()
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
            with _cache_lock:
                cached = _translation_cache.get(preserved_text)
            if cached is not None:
                translated_text = cached
            else:
                translated_text = translate_text(preserved_text, source_lang, target_lang)
                if translated_text is not None:
                    with _cache_lock:
                        _translation_cache[preserved_text] = translated_text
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

if __name__ == '__main__':
    root = Tk()
    gui = TranslationGUI(root)
    root.mainloop()