# 微信每日早安推送

每天早上 8:30（北京时间），自动给微信发一条早安模板消息。

内容包括：当天天气和温度、相恋天数、距离生日的天数（农历生日自动换算成公历）、一句土味情话。

不用自己搭服务器，不用一直开着电脑，用 GitHub Actions 免费定时跑。

## 和原版不一样的地方

这不是 Galphrui/RA 的复刻，是重写的新项目：

- **一个文件就能跑**：只有一个 `main.py`，没有图形界面，没有交互菜单，专门给 GitHub Actions 用的。
- **配置不进仓库**：App Secret、OpenID、模板 ID 全部用环境变量 / GitHub Secrets，不会像原版那样把密钥写进配置文件里提交。
- **修了情话不显示的 bug**：见下面。
- **修了天气接口**：原版主接口每次都返回 1014 签名无效，只能靠备用接口。现在直接用 wttr.in。
- **模板按兼容性选**：发送前先查每个模板真实的占位符，只用能显示情话的模板。

## 情话不显示的原因（已修复）

原版从 5 个模板里随机选 1 个就发，但其中 2 个模板的正文里根本没有 `{{words.DATA}}` 这个占位符，微信接口对模板里没有的字段是直接丢弃的，不报错。所以 API 返回成功，手机上却看不到情话，随机抽到那 2 个模板时（约 40% 的概率）一定不显示。

本版在发送前调微信接口查出每个模板真实的占位符，只用含有 `words` 字段的模板；不含 `words` 的模板会被跳过，并在日志里明确写出来。想用那两个模板的话，去微信公众平台给它们的正文加上 `{{words.DATA}}` 即可。

另外，情话前面加了一个换行，避免它和上一句粘在一起（有两个模板是把 words 直接贴在“天天开心”后面的）。

## 模板格式

去微信公众平台的模板消息里建模板，内容里要有这 5 个字段，例如：

```
今天天气是：{{weather.DATA}}
当前温度：{{temperature.DATA}}°C
今天是我们相爱的第 {{love_days.DATA}} 天
距离我家笨蛋的生日还有 {{birthday_left.DATA}} 天
{{words.DATA}}
```

## 怎么部署

1. 新建一个公开仓库，把这几个文件传上去：`main.py`、`requirements.txt`、`.github/workflows/daily.yml`。
2. 去仓库 Settings -> Secrets and variables -> Actions -> Secrets，添加这 4 个 Secrets：
   - `WECHAT_APP_ID`：微信公众平台测试号的 App ID
   - `WECHAT_APP_SECRET`：测试号的 App Secret
   - `WECHAT_USER_OPENIDS`：接收人的 OpenID，多个用英文逗号隔开
   - `WECHAT_TEMPLATE_IDS`：模板 ID，多个用英文逗号隔开
3. 再去 Settings -> Secrets and variables -> Actions -> Variables，添加（不填就用默认值）：
   - `START_DATE`：相恋起始日期，默认 2025-11-16
   - `CITY`：天气城市，默认 汕尾
   - `BIRTHDAY`：生日 MM-DD，默认 06-26
   - `BIRTHDAY_TYPE`：`lunar` 农历 / `solar` 公历，默认 lunar
   - `BIRTHDAY_IS_LEAP_MONTH`：农历闰月生日 true/false，默认 false
   - `MAX_RETRIES`：发送失败重试次数，默认 3
4. 去 Actions 页面，点 `每日早安推送`，点 `Run workflow`，手动跑一次，确认手机收到消息。
5. 之后每天北京时间 8:30 自动跑。GitHub Actions 定时任务可能延迟几分钟到十几分钟，是正常的。

## 本地测试

```bash
pip install -r requirements.txt
export WECHAT_APP_ID=你的AppID
export WECHAT_APP_SECRET=你的AppSecret
export WECHAT_USER_OPENIDS=接收人的OpenID
export WECHAT_TEMPLATE_IDS=模板ID1,模板ID2
python main.py --check   # 只检测，不发送
python main.py           # 真发一条
```

## 定时时间

工作流文件里是 `cron: "30 0 * * *"`，也就是 UTC 0:30，北京时间 8:30。改时间就改这一行，注意换算成 UTC。
