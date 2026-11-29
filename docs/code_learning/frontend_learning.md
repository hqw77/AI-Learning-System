# 前端技术原理

> 项目前端是 Taro 4 + React 18 + TypeScript，编译产物是微信小程序。以下只讲本项目真实用到的机制。

## 1. Taro 是怎么工作的

| 你写的 | 编译后 |
| --- | --- |
| `<View>` / `<Text>` / `<Image>` | 小程序原生 `view` / `text` / `image` |
| `pages/xxx/index.tsx` 目录 | 小程序的页面（路径即路由） |
| 样式里的 `px` | 经设计稿换算成 `rpx`（750 基准） |
| `Taro.request` / `Taro.login` | 小程序 `wx.request` / `wx.login` |

所以页面代码写起来像 React，但**没有 DOM**，也没有 `window`/`document`；能用的能力都要走 `Taro.*` API。

## 2. 路由与页面栈

- 路由不用注册表：页面路径写在 `app.config.ts` 的 `pages` 数组里，Taro 按目录生成。
- 跳转三种：`Taro.navigateTo`（压栈）、`Taro.switchTab`（切 tab 且清栈）、`Taro.navigateBack`（出栈）。
- 参数只走 URL query，页面里用 `useRouter().params` 读，**且必须是字符串**——本项目把整个对象 `JSON.stringify` 后再 `encodeURIComponent` 塞进去（见 `pages/index/index.tsx` 跳答题页）。

**代价**：URL 长度有限、刷新后状态丢失、参数不校验。工程上的正解是把 quiz 暂存到 storage 或服务端，只传 id。

## 3. 生命周期：为什么用 `useDidShow`

小程序的页面不像 React 组件那样"切走就卸载"。从报告页返回首页时，首页组件**不会重新挂载**，`useEffect` 不会再跑，只有 `onShow` 会触发。

| Hook | 触发时机 | 本项目用在哪 |
| --- | --- | --- |
| `useDidShow` | 页面每次显示（含返回、切 tab） | 首页刷新历史、我的页刷新资料、知识库刷新列表 |
| `useEffect` | 组件挂载/依赖变化 | 启动登录、一次性初始化 |
| `useRouter` | 读路由参数 | 答题页、报告页 |

## 4. 状态管理：没有 store

| 数据 | 存放位置 | 原因 |
| --- | --- | --- |
| 页面内交互状态（loading、选中项） | `useState` | 只在当前页有效 |
| 登录态（token、用户信息） | `Taro.setStorageSync` | 跨页面、跨启动需要 |
| 页面间传递的数据（题库、答题记录） | URL 参数 | 一次性、不需要持久化 |

**为什么不需要 Redux/Zustand**：页面之间没有共享的可变状态，`token` 这种跨页数据放 storage 更简单。代价是数据流不集中，URL 传参一多就难维护。

## 5. 登录闸门：一个 Promise 解决竞态

`services/api.ts` 里：

```ts
let _loginResolve: () => void
const _loginReady = new Promise<void>((resolve) => { _loginResolve = resolve })
export function waitForLogin() { return _loginReady }
export function resolveLogin() { _loginResolve() }
```

页面在请求前 `await waitForLogin()`；`app.ts` 在登录成功、失败、异常三种情况下都调 `resolveLogin()`。

**要点**：这是「一次性闸门」，只解决冷启动的先后顺序，不是"每次请求前都等登录"。若将来支持重新登录，需要改成可重置的 Promise 或状态机。

## 6. 请求层封装

`services/api.ts` 的 `request()` 统一做了三件事：

1. 从 storage 取 token，拼 `Authorization: Bearer xxx`；
2. 判断业务码：`code === 0` 返回 `data`；`4010` 清 token 并抛"登录已过期"；其他抛 message；
3. 默认超时 120 秒（出题/报告是长任务）。

**注意**：后端 HTTP 200 也可能是业务失败，所以判断只看 `body.code`，不看 HTTP 状态码。

## 7. 轮询：`setInterval` + Promise

`pollQuizTask(taskId, onProgress, 8000, 100)`：

- 每 8 秒查一次任务状态；
- `completed` → resolve 结果；`failed` → reject 错误信息；超过 100 次 → reject 超时；
- 任何分支都要 `clearInterval`，否则定时器泄漏。

知识库页更进一步：每篇文档一个定时器，存在 `useRef<Record<string, timer>>` 里，页面卸载时统一清（`useEffect` 的 cleanup）。

## 8. 微信授权

| 能力 | 用法 | 注意 |
| --- | --- | --- |
| 头像 | `<Button openType="chooseAvatar" onChooseAvatar={...}>` | 必须用 Button，不能用普通文件选择器 |
| 昵称 | `<Input type="nickname">` | 选择后触发 `onInput`，事件里拿值再提交 |
| 登录 | `Taro.login()` → code → 后端换 token | code 一次性、5 分钟失效 |

## 9. 类型设计

所有接口类型集中在 `services/api.ts`，与后端 `models/*.py` 一一对应。

| 类型 | 对应后端 | 备注 |
| --- | --- | --- |
| `Question` | `models/quiz.py` `Question` | `answer` 是数组，单选也是 `["A"]` |
| `QuizData` | `QuizGenerateResponse` | 多一个 `image_notice` 提示位 |
| `ReportData` | `ReportOutput` | `accuracy` 口径见后端 |
| `KnowledgeDocumentStatusEnum` | `kb_documents.status` 枚举 | 三态字符串 |

**约束**：类型是手写的，不是从后端生成的，所以后端改字段必须同步这里（无编译期保障）。

## 10. 样式

- 设计稿 750 宽，写 `px`，Taro 编译时换算成 `rpx`；
- 每个页面一个 scss，全局变量在 `app.scss`；
- 没有 UI 组件库，弹窗/开关/卡片都是手写样式。

## 11. 已知的前端弱点

| 问题 | 说明 |
| --- | --- |
| URL 传整包 JSON | 题量大时超长度限制，刷新丢状态 |
| 登录闸门不重置 | 重新登录场景未覆盖 |
| 无错误边界 | 单个页面渲染异常会让当前页白屏 |
| 无测试 | 判分、轮询等逻辑只靠手工验证 |
| 类型手工同步 | 后端字段变更不会在前端报错 |
