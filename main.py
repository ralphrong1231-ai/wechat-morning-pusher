#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
微信每日早安推送（重构版）

每天早上 8:30（北京时间）由 GitHub Actions 定时运行，
给配置的微信用户发一条模板消息，内容包括：
  - 当天天气和温度（汕尾，可改）
  - 相恋天数
  - 距离生日的天数（农历生日，自动换算成公历）
  - 一句土味情话

配置全部来自环境变量，不写在代码和仓库里。
在 GitHub Actions 里用 Repository Secrets 填写，本地运行时用 .env 或环境变量。

必需的环境变量：
  WECHAT_APP_ID        微信公众平台测试号 App ID
  WECHAT_APP_SECRET    微信公众平台测试号 App Secret
  WECHAT_USER_OPENIDS  接收人的 OpenID，多个用英文逗号隔开
  WECHAT_TEMPLATE_IDS  模板 ID，多个用英文逗号隔开

可选的环境变量（括号里是默认值）：
  START_DATE           相恋起始日期 YYYY-MM-DD（2025-11-16）
  CITY                 天气城市（汕尾）
  BIRTHDAY             生日 MM-DD（06-26）
  BIRTHDAY_TYPE        lunar 农历 / solar 公历（lunar）
  BIRTHDAY_IS_LEAP_MONTH  农历闰月生日 true/false（false）
  MAX_RETRIES          发送失败最多重试几次（3）
  TEMPLATE_ID          只用这一个模板（不填则从兼容的模板里随机选一个）
  DRY_RUN              true 只检测不发送 / false 真发（false）

用法：
  python main.py              # 检测 + 发送
  python main.py --check      # 只检测，不发送
  python main.py --dry-run    # 同 --check

修复说明（针对原版的 bug）：
  原版从 5 个模板里随机选 1 个就直接发，但其中 2 个模板
  （kYkmbRxJPfy6YgmZdgkTmYzImDzC8q7XepU5lQ91VEg、
   j84hm89lLP_zDqDb6DAeEGXI_oypojpjrsqgzjCK2SA）
  的正文里根本没有 {{words.DATA}} 这个占位符。
  微信接口对模板里没有的字段是直接丢弃的，不报错，
  所以 API 返回成功，手机上却看不到土味情话——
  随机抽到那 2 个模板时（约 40% 的概率）一定不显示。
  本版在发送前先调微信接口查出每个模板的真实占位符，
  只用含有 words 字段的模板；不含 words 的模板会被跳过并
  在日志里明确写出来。想用那两个模板的话，
  去微信公众平台给它们的正文加上 {{words.DATA}} 即可。
  另外，情话前面加了一个换行，避免它和上一句粘在一起
  （另两个模板里 words 是直接贴在“天天开心”后面的）。

  原版天气主接口 autodev.openspeech.cn 每次都返回
  code 1014 sign 签名无效，只能靠备用接口。本版直接用
  wttr.in 做主接口，不再请求那个已经失效的接口。
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import random
import re
import sys
import time
from datetime import date, datetime
from typing import Any

import requests
from lunardate import LunarDate
from wechatpy import WeChatClient
from wechatpy.client.api import WeChatMessage

logging.basicConfig(
    level=logging.INFO,
    format="[% (asctime)s] [%(levelname)s] %(message)s".replace("% (asctime)s", "%(asctime)s"),
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("morning-pusher")

PLACEHOLDER_RE = re.compile(r"\{\{(\w+)\.DATA\}\}")

LOCAL_QUOTES: list[str] = [
    "今天也要做那个闪闪发光的自己。",
    "慢一点没关系，重要的是一直在向前。",
    "你认真生活的样子，本身就很迷人。",
    "愿你今天有好天气，也有好心情。",
    "别着急，想要的都会在路上。",
    "生活不是赶路，而是感受沿途的每一次温柔。",
    "你已经很棒了，剩下的交给时间。",
    "愿你所遇皆温暖，所行皆坦途。",
]

WEATHER_TRANSLATIONS: dict[str, str] = {
    "patchy rain nearby": "附近有零星小雨",
    "light rain": "小雨",
    "moderate rain": "中雨",
    "heavy rain": "大雨",
    "patchy light rain": "零星小雨",
    "patchy moderate rain": "零星中雨",
    "patchy heavy rain": "零星大雨",
    "sunny": "晴",
    "clear": "晴",
    "partly cloudy": "多云",
    "cloudy": "多云",
    "overcast": "阴",
    "mist": "薄雾",
    "fog": "雾",
    "thunderstorm": "雷暴",
    "light drizzle": "毛毛雨",
    "moderate or heavy rain shower": "阵雨",
    "light rain shower": "小阵雨",
    "moderate or heavy showers of rain": "强阵雨",
    "patchy light drizzle": "零星毛毛雨",
    "patchy snow nearby": "附近有零星小雪",
}


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def env_list(name: str) -> list[str]:
    raw = os.environ.get(name, "")
    return [x.strip() for x in re.split(r"[,\n]+", raw) if x.strip()]


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "y") or default


def random_color() -> str:
    return "#{:06x}".format(random.randint(0, 0xFFFFFF))


# ---------------------------------------------------------------- 天气
def translate_weather(text: str) -> str:
    if not text:
        return "未知"
    normalized = text.strip().lower()
    if normalized in WEATHER_TRANSLATIONS:
        return WEATHER_TRANSLATIONS[normalized]
    for key, value in WEATHER_TRANSLATIONS.items():
        if key in normalized:
            return value
    return text


def get_weather(city: str) -> tuple[str, int]:
    """主接口 wttr.in。原版的 autodev 接口已失效（1014 签名无效），不再使用。"""
    city = city[:-1] if city.endswith("市") else city
    headers = {"User-Agent": "Mozilla/5.0 Python Weather Client"}
    url = f"https://wttr.in/{city}"
    for attempt in range(3):
        try:
            res = requests.get(
                url, params={"format": "j1", "lang": "zh-cn"}, headers=headers, timeout=10
            )
            if res.status_code != 200:
                log.warning("wttr.in HTTP %s，第 %s 次", res.status_code, attempt + 1)
                time.sleep(2)
                continue
            current = res.json().get("current_condition", [])
            if not current:
                log.warning("wttr.in 返回为空，第 %s 次", attempt + 1)
                time.sleep(2)
                continue
            info = current[0]
            temp_c = info.get("temp_C")
            if temp_c is None:
                log.warning("wttr.in 缺少 temp_C，第 %s 次", attempt + 1)
                time.sleep(2)
                continue
            desc = "未知"
            for key in ("lang_zh-cn", "lang_zh", "weatherDesc"):
                values = info.get(key)
                if isinstance(values, list) and values:
                    desc = values[0].get("value", "未知")
                    break
                if isinstance(values, str) and values:
                    desc = values
                    break
            return translate_weather(desc), math.floor(float(temp_c))
        except Exception as exc:  # noqa: BLE001 - 网络失败要重试，不要直接崩
            log.warning("wttr.in 请求失败: %s，第 %s 次", exc, attempt + 1)
            time.sleep(2)
    raise RuntimeError("天气接口连续 3 次失败，请稍后重试")


# ---------------------------------------------------------------- 日期
def love_days(start_date: str) -> int:
    start = datetime.strptime(start_date, "%Y-%m-%d").date()
    today = date.today()
    if start > today:
        log.warning("起始日期晚于今天，按 0 天处理")
        return 0
    return (today - start).days + 1


def next_solar_birthday_from_lunar(month: int, day: int, is_leap: bool, today: date) -> date:
    candidates: list[date] = []
    for year in range(today.year, today.year + 4):
        try:
            solar = LunarDate(year, month, day, int(is_leap)).to_solar_date()
            if solar >= today:
                candidates.append(solar)
        except Exception:
            continue
    if not candidates:
        raise ValueError("找不到未来几年内对应的公历生日，请检查农历日期或闰月设置")
    return min(candidates)


def birthday_left(birthday: str, birthday_type: str, is_leap: bool) -> tuple[int, str]:
    today = date.today()
    month, day = (int(x) for x in birthday.split("-"))
    if birthday_type == "solar":
        candidate = date(today.year, month, day)
        if candidate < today:
            candidate = date(today.year + 1, month, day)
    else:
        candidate = next_solar_birthday_from_lunar(month, day, is_leap, today)
    return (candidate - today).days, candidate.strftime("%Y-%m-%d")


# ---------------------------------------------------------------- 情话
def parse_shadiao(data: dict[str, Any]) -> str:
    inner = data.get("data")
    if isinstance(inner, dict):
        return str(inner.get("text", "")).strip()
    if isinstance(inner, str):
        return inner.strip()
    return str(data.get("text", "")).strip()


def parse_hitokoto(data: dict[str, Any]) -> str:
    return str(data.get("hitokoto", "")).strip()


def get_words() -> str:
    headers = {"User-Agent": "Mozilla/5.0 Python Quote Client"}
    apis = [
        ("沙雕彩虹屁", "https://api.shadiao.pro/chp", parse_shadiao),
        ("一言", "https://v1.hitokoto.cn/?encode=json", parse_hitokoto),
    ]
    for name, url, parser in apis:
        try:
            res = requests.get(url, headers=headers, timeout=10)
            if res.status_code != 200:
                log.warning("%s HTTP %s", name, res.status_code)
                continue
            text = parser(res.json())
            if text:
                log.info("情话来源: %s", name)
                return text[:120]
        except Exception as exc:  # noqa: BLE001
            log.warning("%s 获取失败: %s", name, exc)
    log.warning("情话接口不可用，使用本地备用文案")
    return random.choice(LOCAL_QUOTES)


# ---------------------------------------------------------------- 模板
def fetch_template_fields(client: WeChatClient) -> dict[str, set[str]]:
    """调微信接口查每个模板真实的占位符，返回 {template_id: {字段名}}。"""
    try:
        result = client.template.get_all_private_template()
    except Exception as exc:
        log.warning("查询模板列表失败，将按原配置直接发送: %s", exc)
        return {}
    fields: dict[str, set[str]] = {}
    for item in result.get("template_list", []):
        tid = item.get("template_id", "")
        content = item.get("content", "")
        if tid:
            fields[tid] = set(PLACEHOLDER_RE.findall(content))
    return fields


def choose_template(
    template_ids: list[str],
    fields_by_id: dict[str, set[str]],
    forced: str = "",
) -> str:
    """只选含有 words 字段的模板。不含 words 的模板发了也看不到情话。"""
    if forced:
        if forced not in template_ids:
            raise ValueError(f"指定的模板 {forced} 不在模板列表里")
        found = fields_by_id.get(forced)
        if found is not None and "words" not in found:
            raise ValueError(f"指定的模板 {forced} 没有 words 字段，情话发了也看不到")
        return forced

    compatible = [tid for tid in template_ids if "words" in fields_by_id.get(tid, {"words"})]
    incompatible = [tid for tid in template_ids if tid not in compatible]
    for tid in incompatible:
        log.warning(
            "跳过模板 %s：正文里没有 {{words.DATA}}，情话发了也看不到，"
            "请去微信公众平台给它加上 {{words.DATA}}",
            tid,
        )
    if not compatible:
        raise RuntimeError(
            "所有模板都没有 words 字段，情话无法显示。"
            "请去微信公众平台给至少一个模板加上 {{words.DATA}}"
        )
    chosen = random.choice(compatible)
    log.info("本次使用模板 %s（兼容模板共 %s 个）", chosen, len(compatible))
    return chosen


def build_template_data(weather: str, temperature: int, days: int, left: int, quote: str) -> dict[str, dict[str, str]]:
    # 情话前面加换行：有两个模板是把 words 直接贴在“天天开心”后面，
    # 不加换行会粘成一句。已有换行的模板多一个空行也无妨。
    quote_value = "\n" + quote.strip()
    color = random_color()
    return {
        "weather": {"value": weather},
        "temperature": {"value": str(temperature)},
        "love_days": {"value": str(days)},
        "birthday_left": {"value": str(left)},
        "words": {"value": quote_value, "color": color},
    }


# ---------------------------------------------------------------- 主流程
def main() -> int:
    parser = argparse.ArgumentParser(description="微信每日早安推送")
    parser.add_argument("--check", action="store_true", help="只检测，不发送")
    parser.add_argument("--dry-run", action="store_true", help="只检测，不发送")
    args = parser.parse_args()
    dry_run = args.check or args.dry_run or env_bool("DRY_RUN")

    app_id = env("WECHAT_APP_ID")
    app_secret = env("WECHAT_APP_SECRET")
    user_ids = env_list("WECHAT_USER_OPENIDS")
    template_ids = env_list("WECHAT_TEMPLATE_IDS")
    if not app_id or not app_secret:
        log.error("缺少 WECHAT_APP_ID 或 WECHAT_APP_SECRET")
        return 1
    if not user_ids:
        log.error("缺少 WECHAT_USER_OPENIDS")
        return 1
    if not template_ids:
        log.error("缺少 WECHAT_TEMPLATE_IDS")
        return 1

    start_date = env("START_DATE", "2025-11-16")
    city = env("CITY", "汕尾")
    birthday = env("BIRTHDAY", "06-26")
    birthday_type = env("BIRTHDAY_TYPE", "lunar").lower()
    if birthday_type not in ("lunar", "solar"):
        birthday_type = "lunar"
    is_leap = env_bool("BIRTHDAY_IS_LEAP_MONTH")
    try:
        max_retries = int(env("MAX_RETRIES", "3"))
    except ValueError:
        max_retries = 3

    client = WeChatClient(app_id, app_secret)
    try:
        _ = client.access_token
    except Exception as exc:
        log.error("微信 API 连接失败: %s", exc)
        return 1
    log.info("微信 API 已连接")

    weather, temperature = get_weather(city)
    log.info("天气: %s %s°C（%s）", weather, temperature, city)
    days = love_days(start_date)
    left, next_birthday = birthday_left(birthday, birthday_type, is_leap)
    log.info("相恋天数: %s 天", days)
    log.info("距离生日: %s 天，下次生日公历 %s", left, next_birthday)
    quote = get_words()
    log.info("本次情话: %s", quote)

    fields_by_id = fetch_template_fields(client)
    try:
        template_id = choose_template(template_ids, fields_by_id, env("TEMPLATE_ID"))
    except (ValueError, RuntimeError) as exc:
        log.error(str(exc))
        return 1

    data = build_template_data(weather, temperature, days, left, quote)
    log.info("发送内容: %s", json.dumps(data, ensure_ascii=False))

    if dry_run:
        log.info("DRY_RUN：只检测，不发送")
        return 0

    wm = WeChatMessage(client)
    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            sent = 0
            for user_id in user_ids:
                result = wm.send_template(user_id, template_id, data)
                log.info("发送成功 -> %s | %s", user_id, result)
                sent += 1
            log.info("全部发送成功: %s/%s", sent, len(user_ids))
            return 0
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            log.error("第 %s/%s 次发送失败: %s", attempt, max_retries, exc)
            if attempt < max_retries:
                time.sleep(3)
    log.error("发送失败，已重试 %s 次: %s", max_retries, last_error)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
