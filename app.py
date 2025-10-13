import json
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from itertools import cycle
from tkinter import Tk, filedialog, StringVar, OptionMenu, Toplevel
from tkinter.ttk import Style, Label, Entry, Button, Progressbar
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Thread, Lock
import hashlib
import os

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

# 优化1: 创建全局会话对象，使用连接池和重试机制
def create_session():
    """创建优化的requests会话，带有连接池和重试策略"""
    session = requests.Session()
    retry_strategy = Retry(
        total=3,
        backoff_factor=0.3,
        status_forcelist=[429, 500, 502, 503, 504],
    )
    adapter = HTTPAdapter(
        pool_connections=20,  # 连接池大小
        pool_maxsize=20,      # 最大连接数
        max_retries=retry_strategy
    )
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session

# 全局会话对象
_session = create_session()
_session_lock = Lock()

# 优化2: 预编译正则表达式，避免重复编译
TAG_PATTERN = re.compile(r'<[^>]+>')

# 优化3: 翻译缓存，避免重复翻译相同内容
_translation_cache = {}
_cache_lock = Lock()

def get_cache_key(text, source_lang, target_lang):
    """生成缓存键"""
    content = f"{text}|{source_lang}|{target_lang}"
    return hashlib.md5(content.encode('utf-8')).hexdigest()

def preserve_tags(text):
    """优化的标签保留函数，使用预编译的正则表达式"""
    tags = TAG_PATTERN.findall(text)
    for i, tag in enumerate(tags):
        text = text.replace(tag, f"{{TAG{i}}}")
    return text, tags

    
def translate_text(text, source_lang, target_lang, max_retries=5):
    """优化的翻译函数，添加缓存和会话复用"""
    # 检查缓存
    cache_key = get_cache_key(text, source_lang, target_lang)
    with _cache_lock:
        if cache_key in _translation_cache:
            return _translation_cache[cache_key]
    
    headers = {'Content-Type': 'application/json'}
    data = json.dumps({
        'text': text,
        'source_lang': source_lang,
        'target_lang': target_lang
    })
    retries = 0

    while retries < max_retries:
        url = next(endpoints_cycle)
        try:
            # 使用全局会话对象，带有连接池
            with _session_lock:
                response = _session.post(url, headers=headers, data=data, timeout=8)
            
            if response.status_code == 200:
                result = response.json()['data']
                # 保存到缓存
                with _cache_lock:
                    _translation_cache[cache_key] = result
                return result
            else:
                print(f"连接错误，状态码: {response.status_code} - {response.text}，正在重试...")
        except requests.exceptions.RequestException as e:
            print(f"请求异常: {e}，正在重试...")
        retries += 1
        time.sleep(0.5)  # 优化: 减少等待时间

    print(f"节点翻译失败，已达到最大重试次数: {max_retries}")
    return None


def translate_xml_file(file_path, source_lang, target_lang):
    """优化的XML翻译函数，改进并发处理和进度更新"""
    tree = ET.parse(file_path)
    root = tree.getroot()

    text_nodes = [node for node in root.iter() if node.text and not node.text.isspace()]
    total_nodes = len(text_nodes)

    progress_window = Toplevel()
    progress_window.title('翻译进度')
    progress_var = StringVar(progress_window, '0%')
    progress_label = Label(progress_window, textvariable=progress_var)
    progress_label.pack()
    progress_bar = Progressbar(progress_window, orient='horizontal', length=300, mode='determinate', maximum=total_nodes)
    progress_bar.pack(pady=10)
    progress_window.update()

    completed_count = 0
    progress_lock = Lock()
    
    # 优化5: 减少GUI更新频率
    update_interval = max(1, total_nodes // 100)  # 最多更新100次

    def translate_node(node):
        nonlocal completed_count
        if node.text:
            preserved_text, tags = preserve_tags(node.text)
            translated_text = None
            while translated_text is None:
                try:
                    translated_text = translate_text(preserved_text, source_lang, target_lang)
                except Exception as e:
                    print(f"翻译节点文本时出现异常: {e}，正在重试...")
                    time.sleep(0.5)
            for i, tag in enumerate(tags):
                translated_text = translated_text.replace(f"{{TAG{i}}}", tag)
            node.text = translated_text
            
            # 优化: 减少进度更新频率
            with progress_lock:
                completed_count += 1
                if completed_count % update_interval == 0 or completed_count == total_nodes:
                    progress_bar['value'] = completed_count
                    progress_var.set(f'翻译进度: {completed_count}/{total_nodes} ({(completed_count/total_nodes)*100:.2f}%)')
                    progress_window.update_idletasks()

    # 优化4: 动态调整线程池大小
    optimal_workers = min(32, max(8, os.cpu_count() * 2))
    
    with ThreadPoolExecutor(max_workers=optimal_workers) as executor:
        # 使用as_completed来处理完成的future，提高效率
        futures = [executor.submit(translate_node, node) for node in text_nodes]
        for future in as_completed(futures):
            try:
                future.result()
            except Exception as e:
                print(f"翻译节点时出错: {e}")

    new_file_path = Path(file_path).stem + f"_{target_lang}.xml"
    tree.write(new_file_path, encoding='utf-8', xml_declaration=True)

    progress_window.destroy()
    return new_file_path

class TranslationGUI:
    def __init__(self, master):
        self.master = master
        self.master.title('XML翻译器 (性能优化版)')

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
