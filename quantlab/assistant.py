"""Opt-in, memory-only Chat Completions client. No model output is executed."""
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPSConnection, HTTPException
import json
from secrets import token_hex
from urllib.parse import urlsplit
from threading import Lock

from .snapshots import decode

SYSTEM = """你是量化研究设计助手。仅生成 A 股底仓做 T 的早盘偏离实验草案。
可用规则固定为 10:00 相对前收下跌买入、上涨卖出，10:02 入场，14:41–14:49 还原。
使用 60 日合成数据。禁止声称预测真实收益，禁止生成代码。若想法超出范围，在 critique 说明差异。
仅返回 JSON 对象，包含 title 中文标题、hypothesis 可证伪的中文假设、thresholds 由 1 至 5 个不同的整数基点组成的数组（1 至 2000，100 代表 1%）、critique 反例和风险。"""


@dataclass(frozen=True)
class Config:
    base: str
    model: str
    key: str = field(repr=False)
    revision: str = field(default_factory=lambda: token_hex(12))


def configure(base: str, model: str, key: str) -> Config:
    if not all(isinstance(v, str) and v.isascii() and v.isprintable() and " " not in v
               for v in (base, model, key)) or not 0 < len(model) <= 160 or len(key) > 4096:
        raise ValueError("检查模型名和密钥，不要包含空格或换行")
    url = urlsplit(base)
    local = url.hostname in ("127.0.0.1", "::1", "localhost")
    if (not url.hostname or url.username is not None or url.query or url.fragment
            or len(base) > 512 or url.port == 0 or "\\" in base
            or not (url.scheme == "https" or (local and url.scheme == "http"))):
        raise ValueError("请填写 HTTPS 接口根地址，只有本机可使用 HTTP")
    if not key and not local:
        raise ValueError("远程模型需要 API 密钥")
    return Config(base.rstrip("/").removesuffix("/chat/completions"), model, key)


def chat(config: Config, messages: list[dict]) -> str:
    url = urlsplit(config.base)
    connection = HTTPSConnection if url.scheme == "https" else HTTPConnection
    headers = {"Content-Type": "application/json"}
    if config.key:
        headers["Authorization"] = "Bearer " + config.key
    client = connection(url.hostname, url.port, timeout=45)
    try:
        body = json.dumps(dict(model=config.model, messages=messages)).encode()
        client.request("POST", url.path + "/chat/completions", body, headers)
        reply = client.getresponse()
        if reply.status != 200:
            raise ValueError(f"模型接口返回 HTTP {reply.status}，请检查地址、模型和授权")
        try:
            raw = reply.read(512 * 1024 + 1)
            if len(raw) > 512 * 1024:
                raise ValueError()
            text = decode(raw)["choices"][0]["message"]["content"]
            if not isinstance(text, str) or not text.strip():
                raise ValueError()
            return text.replace(config.key, "[已隐藏]") if config.key else text
        except (KeyError, IndexError, TypeError, ValueError, RecursionError):
            raise ValueError("模型响应格式错误，需要非流式 Chat Completions 接口") from None
    except (OSError, HTTPException):
        raise ValueError("无法连接模型，请检查网络、证书和接口地址") from None
    finally:
        client.close()


def validate_draft(answer: str) -> dict:
    try:
        draft = decode(answer.strip().removeprefix("```json").removesuffix("```").encode())
        if not isinstance(draft, dict) or set(draft) != {"title","hypothesis","thresholds","critique"}:
            raise ValueError()
        for k, size in (("title", 120), ("hypothesis", 2000), ("critique", 2000)):
            if not isinstance(draft[k], str) or not draft[k].strip() or len(draft[k]) > size:
                raise ValueError()
        values = draft["thresholds"]
        if (not isinstance(values, list) or not 1 <= len(values) <= 5
                or any(type(x) is not int or not 1 <= x <= 2000 for x in values)
                or len(set(values)) != len(values)):
            raise ValueError()
        return draft
    except (ValueError, RecursionError):
        raise ValueError("模型没有返回符合约定的研究草案，请换模型或手动填写") from None


class Assistant:
    def __init__(self):
        self.config = None
        self.lock = Lock()

    def action(self, kind: str, payload: dict) -> dict:
        with self.lock:
            if kind == "configure" and set(payload) == {"base","model","key"}:
                self.config = configure(**payload)
            elif kind == "forget" and not payload:
                self.config = None
            elif kind == "settings" and not payload:
                pass
            elif kind in ("ping","draft"):
                return self._request(kind, payload)
            else:
                raise ValueError("不支持的模型操作")
            cfg = self.config
            return dict(configured=bool(cfg), base=cfg.base if cfg else "https://api.openai.com/v1",
                        model=cfg.model if cfg else "", revision=cfg.revision if cfg else "", prompt=SYSTEM)

    def _request(self, kind: str, payload: dict) -> dict:
        cfg = self.config
        if not cfg or payload.get("revision") != cfg.revision:
            raise ValueError("模型配置已变更，请重新确认")
        if kind == "ping" and set(payload) == {"revision"}:
            chat(cfg, [{"role":"user", "content":"Reply OK"}])
            return {"ok": True}
        idea = payload.get("idea")
        if (kind != "draft" or set(payload) != {"revision", "idea"}
                or not isinstance(idea, str) or not idea.strip() or len(idea) > 2000):
            raise ValueError("请输入 1 至 2000 字的研究想法")
        return validate_draft(chat(cfg, [{"role":"system","content":SYSTEM},
                                         {"role":"user","content":idea}]))
