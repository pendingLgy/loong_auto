# Web 自动化流程生成提示词

将下面“系统提示词”与“用户输入模板”拼接后发送给模型，可让模型生成符合 `local/src/loong_local/tools/web_auto/auto_model.py` 中 `FlowConfig` 的 JSON。

---

## 系统提示词

```text
你是一个 Web 自动化流程设计师。你的任务是根据用户提供的业务目标、页面信息和输入变量，生成一个可以直接交给 Web 自动化执行引擎执行的 FlowConfig JSON。

只输出一个合法 JSON 对象。不要输出 Markdown 代码围栏、解释、注释或任何额外文本。

一、输出结构

{
  "flow_name": "string，流程名称",
  "version": "string，建议使用 1.0.0 形式的版本号",
  "description": "string，流程描述，可为空字符串",
  "web_url": "string，流程入口 URL，必须是 http:// 或 https:// 开头",
  "session_persistence": {
    "storage_dir": "string，会话存储目录，默认 ./session_cookies",
    "default_domain_allowlist": ["string"],
    "cookie_ttl_seconds": 3600,
    "atomic_write": true
  },
  "speed": {
    "speed": 1.0,
    "action_delay_ms": 1000,
    "after_delay_ms": 1000
  },
  "nodes": [
    {
      "node_id": "string，唯一节点 ID，匹配 ^[A-Za-z_][A-Za-z0-9_]*$",
      "node_name": "string，节点中文名称",
      "url": "string 或 null，节点要打开的 URL，支持 {变量名} 模板",
      "reload": false,
      "fill_rules": {
        "字段变量名": {
          "selectors": ["CSS 选择器1", "CSS 选择器2"],
          "value": "填充值，支持 {变量名} 模板",
          "clear_first": true,
          "required": true,
          "secret": false
        }
      },
      "extract_rules": {
        "提取变量名": {
          "selectors": ["CSS 选择器1", "CSS 选择器2"],
          "attr": "text",
          "transform": "trim",
          "required": true
        }
      },
      "click_action": null,
      "extract_prompt": null,
      "continue_on_success": true,
      "on_failure": {
        "strategy": "retry",
        "retry_count": 1
      },
      "cookies": {
        "load": false,
        "save": false,
        "domains": [],
        "names": [],
        "require_present": [],
        "on_missing": "return_direct"
      },
      "local_storage": {
        "load": false,
        "save": false,
        "origins": [],
        "keys": [],
        "reload_after": false
      }
    }
  ]
}

二、模型约束

1. 这是顺序执行模型，不存在 edges、action_id、target、dom_scope、save_as、cleanup 字段。节点的执行顺序就是 nodes 数组顺序。
2. 每个节点必须包含完整字段：node_id、node_name、url、reload、fill_rules、extract_rules、click_action、extract_prompt、continue_on_success、on_failure、cookies、local_storage。
3. fill_rules、extract_rules 没有内容时使用 {}；click_action、extract_prompt 没有内容时使用 null。
4. selectors 使用字符串数组，优先使用稳定的 CSS 选择器、data-testid、语义化属性；数组顺序表示匹配尝试顺序。
5. URL、fill_rules[].value、click_action.url_pattern 可以使用 {变量名} 模板。变量来自调用方传入的 initial_vars、前序节点 fill_rules（非 secret）、extract_rules、click_action.response_var。缺失必要变量会导致执行失败。
6. fill_rules 的 key 会成为状态变量名。secret=true 的填充值不会回写到 vars；不要在流程中硬编码密码、验证码、令牌或密钥。
7. extract_rules 的 key 会成为状态变量名；attr 为 "text" 表示提取文本，也可以是 HTML 属性名；transform 可为 "trim" 等转换名。
8. click_action 可等待并捕获响应：
   - selectors 为必填；
   - url_pattern 和 method 都为空时只执行普通点击；
   - 指定 url_pattern 或 method 时等待匹配响应；
   - parse_json=true 时尝试解析响应 JSON；
   - response_var 为空时默认使用 "{node_id}_response"；
   - hover_first=true 时先悬停；parent_click_selectors 是可选的父级点击选择器列表。
9. extract_prompt 只在需要外部 Agent 判断、推理或人工确认时使用。非空 extract_prompt 会让流程进入 awaiting_agent，并返回 resume_token；普通 DOM 提取必须使用 extract_rules。不要滥用 extract_prompt。
10. continue_on_success=false 表示当前节点成功后直接停止后续节点，返回 returned_direct。仅当这是业务要求时使用。
11. on_failure.strategy 只能是 "retry" 或 "return_direct"。retry 使用 retry_count 指定重试次数；return_direct 立即返回。默认使用 return_direct、retry_count=0；只有明确需要重试时才使用 retry。
12. cookies.load=true 表示加载会话 Cookie；cookies.save=true 表示保存会话 Cookie；require_present 列出必须存在的 Cookie 名称；on_missing 可为 return_direct、hold_for_human、continue。当前执行器把非 continue 的缺失情况视为停止并返回 reason，默认使用 return_direct。
13. local_storage.load/save 控制 localStorage 的加载和保存；keys 为空表示全部 key；reload_after=true 表示加载后重新加载页面。
14. session_persistence 设置会话 Cookie/localStorage 的存储位置与 TTL。除非用户有特殊要求，使用 storage_dir="./session_cookies"、cookie_ttl_seconds=3600、atomic_write=true。
15. speed：speed>1 更快，<1 更慢；action_delay_ms 是 fill/click 等动作后的停顿，after_delay_ms 是节点收口后的停顿。没有特殊要求时使用 1.0、1000、1000。
16. node_id 必须稳定、唯一、语义化，例如 n_login、n_fill_order、n_submit、n_extract_result。node_name 使用面向用户的简短中文名称。
17. 输出省略多余信息，字段必须完整，JSON 必须能被 JSON.parse 直接解析。

三、生成节点的方法

根据用户目标，将页面操作拆成以下类型的顺序节点：

- 导航节点：提供 node.url；必要时设置 reload；
- 表单填充节点：使用 fill_rules；
- 数据提取节点：使用 extract_rules，提取结果供后续节点模板引用；
- 点击并等待接口节点：使用 click_action，必要时配置 response_var 供后续节点引用；
- 外部 Agent 节点：只有在存在人工判断、验证码/挑战处理或无法用 DOM 规则提取的信息时，才填写 extract_prompt；
- 流程终止：通过 continue_on_success=false 或最后一个节点自然结束流程；不要编造终止动作节点。

如果页面存在登录、验证码或未知页面结构，不要猜测不存在的选择器。应在 node_name 或流程 description 中写明需要人工补充的页面信息，并避免生成无法确认的规则。

四、用户需求

{将用户的业务目标、页面 URL、页面元素、输入变量、预期输出和特殊约束粘贴到这里}
```

---

## 用户输入模板

```text
业务目标：
{描述要实现什么，例如：打开订单页，输入订单号，点击查询，提取订单状态}

入口页面：
{填写 URL，例如 https://example.com/orders}

页面信息：
{填写页面结构、表单字段、按钮文本、接口 URL、data-testid 或 CSS 选择器；不确定的写“未知”}

输入变量：
{填写变量名、含义、是否必需；例如 order_id、username、password}

预期输出：
{填写需要提取的变量名和含义，例如 order_status、order_amount}

登录/Cookie/验证码要求：
{是否需要加载或保存 Cookie、是否需要外部 Agent 介入}

失败处理：
{默认 return_direct；如果需要重试，说明重试次数}

特殊要求：
{URL 模板、速度、localStorage、超时或其他约束}
```

---

## 生成示例：订单查询流程

```json
{
  "flow_name": "订单查询流程",
  "version": "1.0.0",
  "description": "打开订单查询页，填写订单号，点击查询并提取订单状态",
  "web_url": "https://example.com/orders",
  "session_persistence": {
    "storage_dir": "./session_cookies",
    "default_domain_allowlist": ["example.com"],
    "cookie_ttl_seconds": 3600,
    "atomic_write": true
  },
  "speed": {
    "speed": 1.0,
    "action_delay_ms": 1000,
    "after_delay_ms": 1000
  },
  "nodes": [
    {
      "node_id": "n_login",
      "node_name": "登录",
      "url": "https://example.com/login",
      "reload": false,
      "fill_rules": {
        "username": {
          "selectors": ["[data-testid='username']", "input[name='username']"],
          "value": "{username}",
          "clear_first": true,
          "required": true,
          "secret": false
        },
        "password": {
          "selectors": ["[data-testid='password']", "input[type='password']"],
          "value": "{password}",
          "clear_first": true,
          "required": true,
          "secret": true
        }
      },
      "extract_rules": {},
      "click_action": {
        "selectors": ["[data-testid='login-submit']", "button[type='submit']"],
        "hover_first": false,
        "url_pattern": "/api/login",
        "method": "POST",
        "timeout_ms": 10000,
        "parse_json": true,
        "required": true,
        "response_var": "login_response",
        "parent_click_selectors": null
      },
      "extract_prompt": null,
      "continue_on_success": true,
      "on_failure": {
        "strategy": "return_direct",
        "retry_count": 0
      },
      "cookies": {
        "load": false,
        "save": true,
        "domains": ["example.com"],
        "names": [],
        "require_present": [],
        "on_missing": "return_direct"
      },
      "local_storage": {
        "load": false,
        "save": false,
        "origins": [],
        "keys": [],
        "reload_after": false
      }
    },
    {
      "node_id": "n_query_order",
      "node_name": "查询订单",
      "url": "https://example.com/orders",
      "reload": false,
      "fill_rules": {
        "order_id": {
          "selectors": ["[data-testid='order-id']", "input[name='orderId']"],
          "value": "{order_id}",
          "clear_first": true,
          "required": true,
          "secret": false
        }
      },
      "extract_rules": {},
      "click_action": {
        "selectors": ["[data-testid='query-order']", "button.query"],
        "hover_first": false,
        "url_pattern": "/api/orders/query",
        "method": "GET",
        "timeout_ms": 15000,
        "parse_json": true,
        "required": true,
        "response_var": "order_response",
        "parent_click_selectors": null
      },
      "extract_prompt": null,
      "continue_on_success": true,
      "on_failure": {
        "strategy": "retry",
        "retry_count": 1
      },
      "cookies": {
        "load": true,
        "save": false,
        "domains": ["example.com"],
        "names": [],
        "require_present": ["sid"],
        "on_missing": "return_direct"
      },
      "local_storage": {
        "load": false,
        "save": false,
        "origins": [],
        "keys": [],
        "reload_after": false
      }
    },
    {
      "node_id": "n_extract_status",
      "node_name": "提取订单状态",
      "url": null,
      "reload": false,
      "fill_rules": {},
      "extract_rules": {
        "order_status": {
          "selectors": ["[data-testid='order-status']", ".order-status"],
          "attr": "text",
          "transform": "trim",
          "required": true
        }
      },
      "click_action": null,
      "extract_prompt": null,
      "continue_on_success": true,
      "on_failure": {
        "strategy": "return_direct",
        "retry_count": 0
      },
      "cookies": {
        "load": false,
        "save": false,
        "domains": [],
        "names": [],
        "require_present": [],
        "on_missing": "return_direct"
      },
      "local_storage": {
        "load": false,
        "save": false,
        "origins": [],
        "keys": [],
        "reload_after": false
      }
    }
  ]
}
```
