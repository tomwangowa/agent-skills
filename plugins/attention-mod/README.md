# 你到底在忙什麼

Claude Code Attention Mod 的本機原型。回到目前工作階段時，面板顯示目標、Claude 的工作脈絡、正在執行的工具、最近證據與待回答訊號。

## 安裝

需要 Claude Code 2.1.352 以上（2.1.352 驗過載入、測試和讀取權限模式；2.1.352 的畫面只看過第二頁與收起行，其他畫面在 2.1.357 與 2.1.358 看過；更舊的版本沒有驗證）。只在 macOS 上跑過；Windows 的路徑格式有處理，但沒有實機驗證。在終端機執行：

```sh
claude plugin marketplace add tomwangowa/agent-skills
claude plugin install attention-mod@tomwangowa --scope user
```

裝好之後，新開的 session 都會載入這個 Mod。不想用時可以停用或移除：

```sh
claude plugin disable attention-mod@tomwangowa
claude plugin uninstall attention-mod@tomwangowa
```

要更新到新版本，兩個指令都要跑（只跑第二個，會拿舊的清單比對，回報「已是最新版」）：

```sh
claude plugin marketplace update tomwangowa
claude plugin update attention-mod@tomwangowa
```

重新啟動 Claude Code 後生效。這個 marketplace 預設不會自動更新；想自動更新，在 Claude Code 輸入 `/plugin`，到 Marketplaces 分頁選 `tomwangowa` 開啟。

Mod 不在 sandbox 裡執行，會以你的使用者權限跑在 Claude Code 裡，安裝前請先看過 `hooks/` 的程式碼。

## 開發時載入

不安裝、只在這次 session 載入：

```sh
claude --plugin-dir "<這個資料夾的路徑>"
```

如果已經安裝過，開發時請先停用已安裝的版本，不然同一個 session 會有兩個面板。

## 開啟

面板預設開啟，不搶輸入焦點；若啟動時未放置，輸入 `/attention`。寬終端機的原生全螢幕模式使用側邊面板，窄終端機則放在輸入框上方。標題後面的「收起面板」按鈕會縮小面板，做法依放置方式而不同：

- **放在輸入框上方（inline）**：面板收成兩行，第一行是標題與「展開面板」，第二行是收起行；再按一次展開。收起的狀態在 `/clear`、`/resume` 與重載外掛後都保留；新的 session 從展開開始。
- **側邊面板（dock）**：面板高度由 Claude Code 決定，外掛縮不了，所以按「收起面板」會關掉面板，並在狀態列下面加一行收起行；輸入 `/attention` 才會重新打開。

收起行長這樣，每一欄一個顏色：

```
Opus 5.6 (high) | agent-skills | main | ctx 12% | 5h left 97% | 7d left 90% | /attention 打開面板
```

依序是模型（努力程度；Claude 模型用狀態列的簡短名稱，Claude Code 沒有簡短名稱的模型，例如 `gpt-5.2-codex`，顯示完整代號）、目錄名稱、git 分支、context 用量（60% 起變黃、80% 起變紅）、訂閱方案 5 小時與 7 天額度的剩餘量（剩 40% 以下變黃、20% 以下變紅）。context 的分母是自動壓縮實際使用的視窗，可能比模型的完整視窗小；算法跟 Claude Code 傳給狀態列指令的 `used_percentage` 相同，每五秒更新一次。讀不到的欄位會省略，太窄時從右邊切掉。

沒有訂閱額度時（例如用 API），額度的位置改放花費，像 `~$5.85`。這是 Claude Code 依公定價的估計，不是帳單；後面多一個問號（`~$5.85?`）表示有用到它不知道價格的模型。訂閱帳號 resume 後、收到第一次回應前還沒有額度讀數，可能會短暫看到花費。

Claude 提問、等你回答時，最前面多一欄黃色的「需要你：…」；工具的授權提示不會出現在這一行，請看原生的授權畫面。inline 的收起行不顯示最後的提示，因為旁邊就有「展開面板」。

側邊面板收起時，這一行接在你自己的狀態列輸出後面，原本的內容不動。畫不出來的時候（沒有多的一行可用、不是終端機，或被管理設定擋掉），改用不上色的一行狀態，前面由 Claude Code 自動加上 `attention-mod:`。

要完全關掉面板，用原生的 ×；關掉後更新不會重新打開，`/attention` 可重開，不送出主 Claude 的新工作提示。

第一頁在側邊面板（dock）用三個圓角框分區：摘要是青色，外部輸入是洋紅，「即時」框依狀態變色——有工具在跑是綠色，有東西等你是黃色，閒置時用終端機預設色。放在輸入框上方時（inline）維持原本的版面，欄位名稱上色，「動作」「需要你」前面多了狀態點 ●，底部的附註變淡。這是 `預設` 的顏色，用終端機的具名色，會跟著你的終端機主題走；換 theme 見下面的「第三頁（Theme）」。

## 第二頁（更多）

按 `2` 或「更多」。在側邊面板，這一頁的框線用目前 theme 的主色（跟第一頁的摘要同色），文字用終端機預設色；放在輸入框上方時沒有框線，也就不上色：

- 工作目錄與 git 分支。不是 git 資料夾、還沒有 commit、分離 HEAD 都會照實寫。
- 模型（完整代號）、努力程度、權限模式。權限模式用 `Shift+Tab` 切換，按「設定方式」看預設值和啟動旗標。
- Context 用量、累計 token、估計花費。Context 括號裡是已用與自動壓縮視窗的大小；關掉自動壓縮時，後者就是模型的完整視窗。token 是面板載入、`/clear` 或 `/resume` 起累計，含子代理。花費是 Claude Code 對整個對話的估計，含面板自己做摘要的費用，所以跟 token 累計不會完全對得上。
- 額度剩餘、已載入的 skill 與 MCP 工具數、回饋表單。

## 第三頁（Theme）

按 `3` 或「Theme」，或輸入 `/attention 3`。這一頁列出每個 theme 在目前背景下的樣子，按「套用到深色」或「套用到淺色」就會換掉。面板放不下時用滾輪往下捲。共七個 theme：

- `預設`：終端機具名色，欄位用 `|` 隔開。
- `暖流`：收起行是橘、白、黑色塊，用 `‹‹‹` 隔開；面板的摘要與第二頁的框線是橘色。淺色背景改用淡橘色塊與較深的橘色字。
- [`Catppuccin`](https://github.com/catppuccin/palette)：紫色分隔，柔和。
- [`Dracula`](https://draculatheme.com/spec)：亮粉紅分隔（淺色背景是酒紅），顏色鮮豔。
- [`Tokyo Night`](https://github.com/folke/tokyonight.nvim)：藍色分隔。
- [`Everforest`](https://github.com/sainnhe/everforest)：綠色分隔，低彩度。它的主色跟「充裕」同一個綠，所以分隔色塊、標題，以及第二頁框線的綠色只是配色，不代表狀態。
- [`Rosé Pine`](https://github.com/rose-pine/neovim)：淡玫瑰色分隔。

後五個的色碼取自連結裡各專案公布的配色，跟那些專案沒有隸屬關係。有兩處不同：淺色背景時，資料夾、context 與額度的色塊仍用深色底，黃綠字才看得清楚，部分文字也取自同專案的深色版；Everforest 淺色版的面板文字調深過，不是官方色碼。Rosé Pine 沒有正綠色，「充裕」用它的灰綠色。

不管哪個 theme，黃色都表示等你或用量偏高，綠色是執行中或充裕，紅色是失敗或快用完。

也可以在 `/config` 改，共四個設定：

| 設定 | 選項 | 預設值 |
|---|---|---|
| 深色背景的 theme（`darkTheme`） | 上面七個 | `預設` |
| 淺色背景的 theme（`lightTheme`） | 上面七個 | `預設` |
| 終端機背景（`background`） | `自動`、`深色`、`淺色` | `自動` |
| 收起行的分隔符號（`separator`） | `跟著 theme`、`‹‹‹`、`<<`、`/`、`\|`、`~~`、`圖示` | `跟著 theme` |

- `圖示` 把分隔符號換成下一欄的圖示：資料夾、git 分支、context 儀表、5 小時時鐘、7 天日曆，沒有額度時是花費的錢幣符號；「需要你」出現時，模型前面是晶片。每個 theme 都能用。
- 圖示看得到就不用做任何事。變成方框或問號時，表示終端機目前的字型沒有這些圖示：安裝 [Nerd Font](https://www.nerdfonts.com/font-downloads) 字型並在終端機的設定選用，或改回其他分隔符號。外掛不附字型，也讀不到終端機用的字型，所以選了圖示時，Theme 頁一律會顯示安裝提醒。
- `自動` 依 Claude Code 的 `/theme` 判斷。選 Auto 或自訂主題時判斷不出來，會當成深色；你的終端機是淺色的話，把「終端機背景」改成 `淺色`。
- 側邊面板的底色由 Claude Code 的主題決定，所以它的深淺版跟著那個主題，不受「終端機背景」影響。
- 改這些設定時 Claude Code 會重載外掛。收起狀態和頁碼會保留；第二頁的 token 累計會從零開始，努力程度要等下一次模型請求才會再出現，還沒送出的回饋草稿會清空。
- 筆記有文字還沒存好時，「套用」會先擋下來，避免重載時弄丟；正在存檔時再按一次就好。
- 在 `/config` 改設定會直接重載，不會先檢查筆記。剛打完的字要先按 Enter 存好，存檔失敗或超過字數的內容會遺失。

## 回饋

面板底部的「回饋」按鈕可回報使用問題或改善建議。輸入內容（可用 `bug:` 或 `idea:` 開頭分類）後按 Enter，面板會產生一條 Teams 連結；點開後 Teams 會開啟與收件人的聊天並預填好訊息，確認後在 Teams 按 Enter 才會送出。也可以按「複製內容」取得純文字，自行貼到其他地方。

### 設定收件人

回饋要傳給誰，由外掛設定 `feedbackRecipient` 決定，值是收件人的 Teams 登入 email。為了不把任何地址放進公開 repo，程式碼沒有預設值，**每位使用者安裝後都要自己填一次**；請向維護者 tom_wang 索取收件人的 Teams 登入 email。

兩種設定方式：

1. 安裝時的設定畫面，或之後輸入 `/config`，找到「回饋收件人」欄位修改（Mod 會用新值重新載入）。
2. 直接編輯 `~/.claude/settings.json`（`you@example.com` 換成收件人的地址）：

   ```json
   {
     "pluginConfigs": {
       "attention-mod": {
         "options": { "feedbackRecipient": "you@example.com" }
       }
     }
   }
   ```

   用 `--plugin-dir` 載入時，key 是 `attention-mod`（或 `attention-mod@inline`）；從 marketplace 安裝時的 key 可能是 `attention-mod@tomwangowa`，還沒實機確認，請以 `/config` 實際寫入的內容為準。

沒設定時，按下面板的「回饋」會在表單裡顯示設定步驟（輸入 `/config`、填「回饋收件人」、儲存），並只提供「複製內容」；填了但不是單一合法 email 時，開頭改成「目前的值不是單一合法 email，請重新設定」，其餘相同。兩種情況都可以先輸入內容，複製出來的文字和傳給收件人的訊息相同（含 `[attention-mod …]` 標籤）。收件人要和你在同一個 Teams 租戶，才找得到對方。

- 回饋表單不送出任何網路請求，也不寫檔、不存 store；是否送出由你在 Teams 決定。
- 連結只含你輸入的文字和分類標籤，不附帶對話、路徑、工具內容或 session 資訊。
- 連結長度上限約 2,000 字元（編碼後），中文一字佔 9 字元。收件人 email 約 25 字元時，單行輸入大約 200 個中文字或 1,800 個英文字母；email 越長可用的越少。超過會截斷連結內的文字並提示，「複製內容」永遠是完整文字。
- 草稿只在記憶體，重載、`/clear`、`/resume` 或結束 session 後清空。

## 資訊怎麼來

「動作」「需要你」來自原生事件。「目標」「脈絡」「證據」由獨立的 `haiku` 呼叫整理既有對話與工具節錄，摘要保留來源識別。資料只存在 Mod 記憶體，不使用 store、不另讀工作區檔案。Claude Code 本身仍依其設定保存原本的對話。

「外部輸入」列出最近 3 筆不是你打、但進了 Claude context 或顯示在對話裡的內容，例如 hook 注入、附件、工具帶進來的內容；背景工作回報、排程或其他 session 送進來的訊息會不會列出，還沒實機確認。notice 也會列出，不過它只顯示在畫面上，model 不會讀到。附時間、種類、來源，最新 2 筆另外附單行節錄。它只顯示，不會成為摘要素材；資料只在記憶體，`/clear`、resume、重載後清空。已知的系統附件（token 提醒、環境、工具清單等）由 `hooks/inputs.js` 的黑名單濾掉，沒見過的種類照樣顯示。事後追查請看對話紀錄 JSONL，每一列都有時間。

有新素材才呼叫模型，開始時間至少相隔 60 秒，同時最多一個；素材含 JSON 和省略標記最多 8,000 個 Unicode 字元，回應最多 512 tokens，15 秒逾時。模型呼叫會使用你的 Claude 用量，實際金額或方案消耗沒有固定估計值。

回應接受原文 JSON，或完整、單一的 JSON code block；只移除完整外框，夾帶說明仍拒絕。脈絡引用須來自 Claude 發言，證據引用須來自工具結果，不能引用工具參數或使用者要求當作結果。

模型失敗或回應不符合格式時，保留原摘要及其時間，顯示「摘要更新失敗」。來源引用存在不代表內容已經驗證；假設仍須保留假設語氣。工具成功、回合結束或一段時間沒有事件，都不表示任務完成。

「目前沒有待回覆訊號」表示未觀測到等待。權限路由 `ask` 只能顯示「等待狀態不明」；確實畫出主工作問題介面，才顯示等你回答。0.4.7 起不再聽權限通知（`classic.Notification`）：有 managed settings 的機器上，Claude Code 內建的 `cc-plugin-sec-default` 會讓 `classic.*` 事件繞過使用者裝的 plugin，所以權限提示一律只顯示「等待狀態不明」。

新提示使舊摘要失效，執行中的工具仍繼續追蹤。clear／resume 切換使舊資料失效；在途模型呼叫仍持有鎖，較晚到達的舊回應不回填新任務。clear／resume 後若沒有重啟事件，會等待原生工作階段識別改變再恢復摘要。重載會重建目前對話，不繼承等待訊號。恢復素材的時間是本次讀取時間，不能拿來當原訊息的發生時間。

## 驗證

```sh
claude plugin validate --strict .
claude plugin test .
```

原生測試包含有界素材、來源與格式驗證、並行工具、慢模型、失敗、重設、節流、面板與本機指令；不會真的呼叫模型或執行 Bash。

[原型結果與尚未驗證項目](docs/prototype-results.md)、[設計](docs/superpowers/specs/2026-10-03-attention-mod-design.md)、[本機 API 契約](docs/runtime-api.md)。
