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
- **日期按北京时间算**：GitHub Actions 的服务器是 UTC 时间，凌晨跑的时候 UTC 还是前一天，相恋天数和生日倒计时会少算一天。现在代码里固定用北京时间算日期。

## 情话不显示的原因（已修复）

原版从 5 个模板里随机选 1 个就发，但其中 2 个模板的正文里根本没有 `{{words.DATA}}` 这个占位符，微信接口对模板里没有的字段是直接丢弃的，不报错。所以 API 返回成功，手机上却看不到情话，随机抽到那 2 个模板时（约 40% 的概率）一定不显示。

还有更隐蔽的问题，都是多次真机测试证实的：

1. `{{words.DATA}}` 在正文最后、后面没有文字时，微信不显示它。
2. `{{words.DATA}}` 单独占一行、前面没有文字时，微信也不显示它，而且连后面那行固定文字也不显示。
3. 情话的值里面如果带换行，微信只显示换行前面的部分，后面的全丢掉。

所以本版只用满足这个条件的模板：`{{words.DATA}}` 和前面的文字在同一行、后面还有文字，例如“祝我家笨蛋天天开心，`{{words.DATA}}`”。情话在发送前会把所有空白（包括换行）折成一个空格。

颜色：试了深蓝、紫色、纯红三种颜色，手机上全是黑色。日志证明颜色确实发出去了，但微信就是不显示，说明这个测试号的模板消息不渲染颜色。所以本版不设颜色，只发纯文本；如果以后换成正式公众号，再把颜色加回来就行。

情话太长也会显示不全：22 个字的情话只显示了前 20 个字加“…”，18 个字的能完整显示。所以本版只用 18 个字以内的情话，接口返回的太长就多取几次找一句短的，实在没有就用本地短句。

现在每天用的是新建的模板，标题“好想好想和你待一块”，内容是：

```
今天天气是：{{weather.DATA}}
当前温度：{{temperature.DATA}}°C
今天是我们相爱的第 {{love_days.DATA}} 天
距离我家笨蛋的生日还有 {{birthday_left.DATA}} 天
祝我家笨蛋天天开心，{{words.DATA}}
我最喜欢的是和你在一起
```

“距离”单独一行，情话跟在“天天开心，”后面，排版就是上面这样。

## 模板格式

去微信公众平台的模板消息里建模板，内容里要有这 5 个字段。注意两点：`{{words.DATA}}` 必须和前面的文字在同一行（不能单独占一行，也不能在正文最后），后面还要有文字；“距离”单独占一行。正确例子：

```
今天天气是：{{weather.DATA}}
当前温度：{{temperature.DATA}}°C
今天是我们相爱的第 {{love_days.DATA}} 天
距离我家笨蛋的生日还有 {{birthday_left.DATA}} 天
祝我家笨蛋天天开心，{{words.DATA}}
我最喜欢的是和你在一起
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
