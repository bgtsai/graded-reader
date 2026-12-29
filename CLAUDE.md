# graded-reader

本機英文小說改寫閱讀器（Windows、Python 小程式＋瀏覽器介面＋llama.cpp）。
完整規格與進度放在擁有者的私人知識庫 handoff 分支（ai-reader），不搬進這個公開 repo。

## 結構
- `graded_reader/`：小程式，執行時只用標準函式庫＋Pillow。
  - `server.py`：伺服器與全部網址（`@route`）。只聽 127.0.0.1，`_guard()` 擋別的網站；新增網址不用另外處理安全。錯誤一律回 `{error, message}`，message 是可以直接顯示的中文。
  - `db.py`：改資料庫結構只能在 `MIGRATIONS` 後面加一段；`copy_db()` 抄資料庫一律用它（最近寫的在 -wal，不能直接複製檔案）。
  - `paths.py`、`place.py`：資料放哪裡。home＝程式旁邊的 `data`（設定 `settings.db`、紀錄、鎖），`Place.data`＝書架、單詞本、改寫、書檔，預設同一個、可以另外選，位置記在 `place.json`。搬一律是抄過去 → 核對 → 改 `place.json`，原本的不刪；開著時搬是 `Database.move()` 換掉連線，其他人拿的還是同一個 `app.db`，所以**不要把 `books.files`、資料庫路徑另外存起來**。改用另一份（書號不同）是整個重開（`Program.restart()`，同一個行程、同一個埠）。`%LOCALAPPDATA%\graded-reader\last.json` 記最近用的是哪個程式資料夾。
  - `carry.py`：「新下載的模型」換位置時，把正在用的模型檔與 llama.cpp 一起搬（真的移動，不留兩份）。同一個磁碟直接改位置；不同磁碟在背景複製、核對，換過去那一下才停模型，改好設定才刪原本的。llama.cpp 的資料夾裡有別的東西就只搬模型。頁面在 `web/carry.js`，問答那一塊 `askBox()` 跟 `place.js` 共用；進度帶 `n`，舊的不畫。
  - `settings.py`：所有設定的預設值與範圍（`SPEC`），新設定加在這裡。
  - `calibre.py`：書庫唯讀；`folder.py`：一般的資料夾當書庫（設定 `folder_path`），唯讀，背景慢慢看、結果記在表 `scan`，編號從 `ID_FROM` 開始，跟 Calibre 的一起由 `books.all_books()` 給 `/api/calibre/books`（兩邊各自的錯誤在 `wrong`）。書架上那一本的身分是檔案內容（跟自己開檔一樣），`scan.book_id` 記住路徑對到哪一本，所以檔案改過還是同一本；`books.py`：書架、書檔、封面、每本書的狀態（`book_state`，位置與書籤都放這）。從書架移除＝放進回收桶（`on_shelf=0` 加 `removed_at`），書檔留 30 天（`KEEP_S`）；過期只刪書檔，`book` 那一列與狀態永遠留著。清空回收桶只能在電腦上。
  - `grade.py`：原文大概是哪一級（估計值）：用字的常用排名＋句長，背景一次算一本，先書架再全部書籍，結果在表 `grade`（檔案沒變就不重算；改算法要加 `VERSION`）。`place()` 給刻度表的落點（0～4，每級一格）。算好推 `grade` 事件，書架頁自己補上。
  - `dictionary.py`：查字與分級排名 `rank()`；`traditional()` 把模型混進來的簡體字換掉。
  - `words.py`：單詞本（word 一個原形一筆、click 每點一次一筆）與模型回答的存檔（answer）；`idle_job()` 是模型閒著時補句子的中文。
  - `segment.py`：切句、段落身分（內文雜湊）；回傳給頁面的位置是 UTF-16。
  - `gpu.py`：顯示卡剩多少、誰占用最多（NVML；別家的顯示卡用 llama.cpp 的數字）。`journal.py`：當機記錄，每一步開始前先寫進硬碟；**不能寫進書的內文**。新增會用到模型的動作要包 `journal.step()`。
  - 顯示卡的規則（`engine.py`）：載入前 `_room()` 不夠就不載入；跑的時候 `_guard()` 每 2 秒看一次，快用完就關掉模型；`LOST`（斷線）與暖機完成前當掉都停住、不重開；上次不正常結束由 `App.first_start()` 先不載入、關掉背景處理。
  - `rewriter.engine` 是手上這一批用的，換來源時要等它停下來才換；問「現在要不要錢、能不能問」一律用 `rewriter.source`（使用者選的那一個）。
  - 模型來源：`app.engine` 是現在用的那一個，`app.local`（`engine.py`）是這台電腦的，外部 API 是 `remote.py` 的 `Remote`，兩個對外的樣子一樣（`ready／state／call()／start／pause／down…`），差別只看 `outside`。換來源一律 `app.use_source(編號)`。
    - `sources.py` 存來源與用量（表 source、usage），`vault.py` 用 Windows DPAPI 加密金鑰；別的系統只放記憶體。金鑰不能出現在回應、紀錄、錯誤訊息裡（`_refused()` 會換掉）；換了網域就要重填。
    - 每家收的參數不同：先送最完整的，被 400／422 退回就照說明調整那一個參數（`RemoteCall._change()`），學到的記在 `learned`。不要寫死哪一家要怎麼送。
    - `Down`＝換一段也一樣的錯：`wait` 有值會自己再試，None 就停住等使用者，**不能一直送**。每次請求（含中斷的）都記 `usage`；到了 `cap`（一個月）就停。
    - 用外部 API 時沒有人在等的事預設都不做：`api_near`；背景處理只做用外部 API 時親手選的書（`paid`）。查字不插隊，跟改寫同時送。
  - `engine.py`：llama-server 的啟動、暖機、重開、暫停；`llm.py`：串流與中斷、讀 `[n]` 編號；中斷是等字時每 0.05 秒看一次旗標，不能改成從別的執行緒 `shutdown()`（Windows 叫不醒）。
  - `rewrite.py`：排程與存檔。寫好的句子先放 `_partial`，隨時可以中斷再接著做；查字用 `ask()` 插隊，同一個 slot 只留最新的問題；沒事做時才跑 `idle_job`，有人要用就中斷。
  - 中文對照（`ZH`）當成第五種「難度」走同一套排程、存檔、漏句處理；`Pair.levels` 是使用者能選的，`Pair.work` 多一個翻譯。`Plan.show` 是畫面上要的（simple／zh），一頁一頁兩種都備齊才做下一頁。輸出過 `traditional()`；翻好一段就抄進 `answer`（`words.keep`），整句卡片與單詞本直接用。
  - `prep.py`：背景處理。眼前的備好後，從目前位置把整本改寫、翻完；頁面沒開也做，所以用 `paras.py` 自己從 EPUB 切段落。`paras.py` 必須跟 `web/reader/paras.js` 切得一模一樣（段落身分是內文雜湊），改一邊就要改另一邊，`tests/test_prep.py` 會比。讓路在 `rewrite.py` 的 `check_running`（stage＝`book`）。
  - 每本書要處理什麼：`book_state` 的 `prep`＝`{mode: auto／pick／off, kinds, paid}`，只能從 `PUT /api/books/<n>/prep` 改（`Prep.choose()`）。暫停另外記在 `prep_hold`（`self` 單獨暫停、`all` 跟著全部暫停），全部暫停＝設定 `prep` 關著；一本的走 `Prep.run()`，書架上三顆的走 `PUT /api/prep`（`run_all()`）。〔提前〕〔延後〕走 `Prep.move()`：跟隔壁那本對調，正在做的是第 0 本，換到第 0 本就停下手上的馬上做它；順序是 `book_state` 的 `prep_first`（數字大的在前），做完就忘掉；`status()` 的 `queue` 是各本排第幾（`_line()`）。狀態帶 `n`（第幾次變）：請求的回應可能比後來推的事件晚到，頁面只收 `n` 不比手上舊的。書架上那一塊（一種語言一條 `rungs()`，圈起來的是打開時看的那一級，由 `shelf.js` 的 `entryOf()`／`enter()` 決定與儲存；書卡上的每一樣資訊能各自收起來＝設定 `shelf_hide`，代碼在 `shelf.js` 的 `SHOWS`，收起來的由 `readyBox()` 的 `more`、`tile()` 放進浮出的卡片 `gr-ui.js` 的 `peek()`）與對話框是 `web/ready.js`，數字來自 `status()` 的 `detail`、`rate`。
  - 模型現在在做什麼：`rewriter.doing`（`{what: near／book／ask／words／story, book_id, title, level}`，沒事是空的），有變就推 `doing` 事件，`hello` 也帶。一件接一件時不清掉，排程真的沒有下一件才清，畫面才不會閃。接著做哪一本是 `prep.status()` 的 `next`。書架標題旁那顆由 `web/prep.js` 的 `modelState()` 決定怎麼寫、`gr-ui.js` 的 `teller()` 畫；新增會用到模型的事，`_errand()` 與 `ERRAND` 要各加一種。
  - 目錄、章名前面的號碼（`VI. Summer Days`）：`heading.py`。號碼不送給模型，送了會拆成兩句回答、後面每行錯一格；自己一句的由 `_pick()` 直接填，跟名稱同一句的（`V. Charlotte`）在 `_request()` 拿掉、收到再放回去。以前做錯的由資料庫升級第 16 步拿掉重做。提示詞、斷句不動。
  - 改寫多加的引號：`quotes.py`。存檔前（`_settle`）逐句跟原句比，原句是從說話中間開始／停在說話中間的，改寫就不留那一個引號；以前做好的由資料庫升級第 11 步整理（原句從 `batch` 拿）。
  - 刪掉做好的：`Prep.drop(書號, 種類)`（`DELETE /api/books/<n>/made/<種類>`、`POST …/restore`），搬到表 `rewrite_bin` 放 30 天；刪的那一種同時從要準備的拿掉，不然馬上重做。
  - 用哪個難度打開：`book_state` 的 `level`（單獨改過才有）與 `view`（original／rewrite，跟這台裝置平常的模式不同時由 `flow.js` 的 `enter()` 只改這一次）。在書裡換難度只記在那一本，不動預設。
  - 原文已經夠簡單的書（`grade` 的級數 ≤ 想看的那一級，只有英文書有）：自動時不改寫、只翻譯，打開直接看原文。判斷在 `prep.py` 的 `plain()` 與 `web/plain.js`，兩邊要一樣。要強行改寫＝在「要處理什麼」打開那一級（`prep` 的 mode `pick`），或在書架、書裡選過（`view`）。
  - `names.py`：人名表，每本書一份（表 `name`、`name_said`、`name_change`、`name_scan`）。加入書架後用大寫掃一遍（語言包 `book.names` 有寫的語言才掃）；翻譯時用得到的譯名附在**使用者訊息**裡，有表上沒有的大寫字才請模型多寫一行 `[0] 名字 = 寫法`（`llm.Numbered` 的 `zero`），回報的要跟原文、譯文都對得上才收。**系統提示詞一字不動**，版本才不會變。譯文留著原文寫法的由 `fix()` 換掉；整個沒寫的先扣在 `job["held"]`，重送那幾句一次（外部 API 不重送）。使用者改譯名走 `Names.set()`：`rewrite`、`rewrite_bin`、`answer` 裡已經翻好的直接換，每一處記在 `name_change` 給〔復原〕；換的時候包在 `rewriter.hush()` 裡，推 `renamed` 事件，閱讀頁 `flow.reword()` 當場換。頁面是 `web/names.js`（書架的「要處理什麼」、閱讀設定、查字卡片三個入口）。
  - `newbook.py`：另存成 EPUB（改寫某一級、中文、原文＋中文）。只換段落標籤中間那一塊（`paras.Node` 的 `inner～end` 是在原始檔裡的位置），其他位元組不動；換完的一章讀不過就整章留原文。斜體、首字這些標籤由 `_marks()` 用同一句裡的同一個字對回去，數量對不上就不加；帶字的算式、圖所在的段落不換。頁面在 `ready.js` 的 `saveAs()`，只有電腦上有。
  - `review.py`：單字複習的排程與紀錄；凌晨 4 點換日。讀書時又查＝忘了（`met()`）。一天總共 `review_day` 個字（`_plan()`）：先排到期的，有空位才放新字，讀書收藏的與單字表的輪流（`turns()`）；一個字一天只佔一個位子，漏掉的天數不累積，〔今天多學〕記在 `review_more`。卡片的 `quick`＝很熟的（`sure()`）與今天剛忘了的：短文不寫它，短文讀完由 `web/review.js` 的 `aside` 接著考單字卡。
  - `wordlist.py`：匯入的單字表（表 `wordlist`、`wordlist_word`；網址 `/api/lists`）。`line_of()` 看一行、`look()` 先給使用者看、`add()` 才存。表裡的字跟單詞本是同一筆 `word`，還沒開始學、讀書也沒查過的不列在單詞本。意思依序用使用者附的（`wordlist_word.zh`）→ 詞典 → 模型（沒有句子，問法是 `words.ALONE`；閒著時補，外部 API 按〔問模型〕才問）。某一級的字也是一張表：`kind`＝`level:B1`，字從 `levels.py` 讀 `levels/en/*.csv`（別人的原檔，不要改；授權在 `THIRD_PARTY.md`，畫面上要寫出處），常用的在前（`Dictionary.common()`＝這個字自己的排名），同一級在學時不能再加。完成日由 `Review.ahead()` 照真的排法一天一天推，排法改了它要跟著改，`tests/test_review.py` 的 `forecast()` 會真的考一遍來比。移除放 30 天；學過的字與附的意思一直留著。例句拿讀過的短文裡那一句（`Stories.met()`）。頁面是 `web/lists.js`，從複習頁打開。
  - `story.py`：複習短文（表 `story`；網址 `/api/story`）。`pick()` 排哪幾個字 → 模型寫 → `parse()`、`Finder` 找出字寫在哪裡 → 翻譯 → 讀的時候 `marks` 只是記著 → `finish()` 才寫進複習紀錄、`undo()` 整批收回。文章存成一句一串片段（要複習的字是 `{w: 第幾個, t: 寫法}`），頁面照順序放。漏寫的字不進 `words`，自然留到下一篇。長度在 `SIZES`（設定 `story_size`，只剩 `FEW` 個字以下一律短的），寫在使用者訊息裡，提示詞不寫死。沒指定類型時給最久沒寫的三種（`genres()`），模型照單字挑，第一行 `Kind:` 說選了哪種，`kind_of()` 讀回來；讀不出來 `genre` 是空的，頁面當成可能是知識短文、照樣註明不保證正確。寫短文讓查字與改寫（`rewrite.py` 的 `Ask.meek`）。先寫好：`_next()` 決定還有什麼可以先做，這台電腦的走 `idle_job()`（設定 `story_ahead`，用過短文之後才做）；外部 API 走 `ahead_outside()`，要在〔短文設定〕打開那一組才會寫（`story_paid` 記哪一組什麼時候打開的，換一組要另外打開），自己開一條執行緒，翻頁、查字不會中斷它，**連續失敗兩次就停到隔天**，單詞本的中文不會跟著花錢。沒打開就按了才寫，`price()` 先估（照長度分開記）。〔短文設定〕是 `story.js` 的 `openStorySettings()`，資料是 `/api/story/options`。頁面是 `web/story.js`，掛在複習頁裡（`review.js` 的 `begin()` 決定現在是哪一種）：`StoryPage.stage` 是現在的畫面（read／wait／offer／none），收到事件只重畫後面沒在讀的；卡片是 `reader/card.js` 的 `Card` 換掉「字在哪裡」與標記的做法（`StoryCard`）。整篇翻譯（〔看翻譯〕）放在每段下面，還沒翻好就 `POST /api/story/<n>/zh` 再翻一次。短文裡查字沒有書號，`/api/dict`、`/api/ask/*`、`/api/words` 要帶 `lang`。
  - `lan.py`：其他裝置。另開一個埠聽區域網路，配對後給 cookie。**新增網址時其他裝置預設不能用**，要用就加進 `ALLOW`；設定要各裝置分開記的加進 `OWN`，共用的加進 `SHARED`，都沒列就只有電腦上能改。`req.device`＝哪台裝置，None＝就在這台電腦。
  - `prompts.py`：八種提示詞（四級、ZH、SENSE、SENTENCE、STORY；STORY 原本的寫在這支、不在語言包），`default()` 來自語言包、使用者可以改，`locked()` 固定接在後面。改過的存在設定 `prompts`（`Pair.slot()`，每種語言各一份），一律用 `app.prompts` 拿，不直接讀 `default()`。版本＝整段的雜湊；**改原本的字會讓使用者做好的全部變成舊版本**，`tests/test_prompts.py` 的 `WAS` 會擋。`only`＝按了〔重做〕，`Store.have()`、`Words._ready()` 只算那個版本；舊的不刪，新的好了才蓋過去。改了之後走 `rewriter.edited()`，跟換模型一樣等手上那一批停下來才生效，所以一批從頭到尾是同一份。頁面是 `web/prompts.js`；開著的書由 `flow.renew()` 接新的。
  - `pick.py`：開 Windows 的選檔視窗（tkinter），網頁拿不到完整路徑所以由小程式開；開不了就請使用者貼上路徑。
  - `__main__.py`：啟動與結束（`Program`，`quit()` 從哪裡呼叫都可以）；`desktop.py`：只開一份（`running.lock` 是系統的檔案鎖、`running.json` 是門牌）、頁面全關自動結束（`IdleQuit`）、小圖示選單的內容。這兩支的判斷在任何系統都測得到。
  - `tray.py`：小圖示、系統通知、訊息視窗，只有它直接呼叫 Windows（ctypes），其他檔不能在最上面 import 它。
  - `notice.py`：要告訴使用者的事一律走 `app.notice.say()`：正在看的頁面回 `/api/notice/<n>/seen` 就只在頁面上說，沒人回才跳系統通知。
  - `download.py`：下載模型與 llama.cpp（固定版本、續傳、SHA-256）；換模型改 `ITEMS`。啟動模型一律走 `app.start_engine()`，不直接呼叫 `engine.start()`。
  - `update.py`、`swap.py`：自動更新（按了才連線）。`update.py` 在程式裡：更新清單 `update.json`（公鑰的指紋 → 簽章 → 才看內容）→ 下載 zip 到程式資料夾的 `update/` → 解開兩份 → 用新版自己的 exe 開 `--replace 工作.json`（進入點 `build/launch.py` 直接走 `swap.py`）→ 看到它開起來才結束自己。`swap.py` 在外面：等舊的結束、備份兩個資料庫、改名換檔、打開新的；新的開好會寫 `update/started`（`arrived()`），開不起來就換回舊的，資料庫被升級過也換回來（升級過的那份留在 `backups/*_undone_*`）。**`swap.py` 不能 import 程式的其他部分**，舊版會用到新版的它，工作.json 的欄位只能加、不能改意思。只動 zip 裡最外層的那幾個名字，`data`、`models`、`update` 不能出現在 zip 裡。沒換成的原因留在 `update/failed.json`。頁面是 `web/about.js`（書架與閱讀頁的「關於」同一份）；換了版本，開著的頁面由 `live.js` 自己重新載入。
  - 發新的一版：改 `graded_reader/__init__.py` 的版本與日期，`changes.json` 加那一版的說明（zh-Hant、en），推上 main；Actions 全部通過後由 `release` 那個 job 用 `build/release.py` 簽、發布。沒寫說明、版本沒有比最新的大，就不發。
  - `checks.py` 只記錄不處理；`export.py` 匯出紀錄；`events.py` 推狀態給頁面。
- `packs/<代碼>/`、`graded_reader/packs.py`：語言包，**一種語言一個**（`pack.json`＋介面文字 `ui.json`）。兩部分可以只做一個：`book`＝那種語言的書（級數、改寫規則、切句、算字、哪些大寫字不是人名、引號、分級界線），`native`＝看那種語言的人（翻譯與查字的提示詞、譯文的引號）。程式裡是 `Language` 的 `.book`（`Book`）、`.native`（`Native`），`Packs.books`、`Packs.natives` 各自列出有做的。**包裡只有資料**，正規表示式由 `segment.Rules`、`segment.Quotes` 組。`Pair`＝一本書的語言＋母語（`levels` 可以改寫成的、`tag` 翻譯存成什麼代碼、`work` 兩者加起來），一律由 `app.books.pair(書號)` 拿，傳進跟語言有關的函式，沒有預設值；使用者在書架上改的語言是 `book_state` 的 `lang`（走 `books.speak()`，每種語言看哪一級各自記著）。頁面拿到的是 `book.pack`（`Packs.public()`），不要在頁面寫死級數或 `ZH`。使用者自己裝的在 `data/packs/<代碼>/`，只做了一部分時另一部分用自帶的；以前分成兩種包的（`format` 1）由 `_merge_old()`、`upgrade()` 自動合成一個。英文以外的段落身分、單詞本的 key 前面加語言代碼。改英文或繁中的包：提示詞、切句差一個字，使用者做好的就對不上，`tests/test_packs.py`、`tests/test_prompts.py` 的 `WAS` 會擋。
- **跟語言有關的清單一律從勾選的拿**（設定 `languages`，`packs.chosen`，一定包含母語）：`/api/packs` 的 `books`＝勾選的、看得了書的，`languages`＝全部的包（只有語言頁用）。書架篩選、預設難度、提示詞、第一次使用的難度都這樣拿，頁面不寫死；勾選、裝、移除之後推 `packs` 事件，開著的書架跟著變。語言的名稱用 `ready.js` 的 `langName(代碼, 包裡寫的)`。第一次使用的母語跟作業系統一樣（`system_native()`），已經在用的人不動；測試由 `fixtures.py` 關掉這一段。
- 設定分兩層（管理者那一層留給 v1.2）：**通用設定**（書架上的〔通用設定〕，`shelf.js` 的 `openUsual()`）與**這本書的**。難度：`book_state` 的 `level` 有寫＝這本單獨改過，沒寫就照設定 `levels`；改通用設定時沒改過的書跟著變，推 `packs` 事件（`what: levels`）。以前加入書架時就記死的由資料庫第 17 步改名 `level_old`，`Books.layer()` 跟通用設定比過一次再決定留不留。左右兩頁：設定 `sides`（`{語言: [左, 右]}`），沒有的照 `compare_left／right`；一律用 `sides_of()`（`settings.py`）、`sidesOf()`（`web/sides.js`）拿，不直接讀那兩個；在書裡換左右改的是那種語言的通用設定。`levels`、`sides` 存的時候只送改到的語言，小程式合進去（`merged()`）。
- `graded_reader/getpack.py`：裝別人做的語言包（GitHub 網址或 zip）。先 `look()` 給使用者看、按了才 `install()`；只認 `pack.json`、`ui.json`，下載只准 `codeload.github.com`。裝、移除之後一律走 `server.packs_changed()`。包哪裡寫錯的訊息在 `packs.py`，會給使用者看，要包 `tr`。頁面是 `web/packs.js`（〔設定〕的「語言」，清單與母語選單第一次使用也用）。給做包的人看的說明在 `docs/語言包.md`、給 AI 的那一段在 `web/make-pack.txt`（語言頁的〔複製說明〕），改了欄位要一起改；國旗在 `ui/flags/`；檢查工具 `tools/pack_check.py`。
- 介面文字：程式裡照樣寫繁體中文，前面包 `tr`（頁面 `ui/text.js`：`` tr`做好 ${p}%` ``；小程式 `graded_reader/text.py`：`tr("做好 {0}%", p)`，寫在最外層的常數用 `mark()`、用的時候再 `tr()`）。母語是別的語言時，換成 `packs/<代碼>/ui.json` 裡同一句對到的；`{0|單數|複數}` 看那個值是不是 1。頁面檔標籤中間的字由 `server.py` 的 `in_native()` 換，不用包。小程式建好之前（已經開著、搬家）要說的話由 `packs.early()` 先讀設定檔裡的母語。母語寫的書（`pack.same`）沒有翻譯：頁面由 `flow.js` 的 `untranslated()` 換掉選過的翻譯，那一格停用。字比中文長的母語包寫 `wide`，版面在 `gr-ui.css` 的 `[data-wide]`。母語的短名稱用 `native`，日期、排序用 `locale`，不要寫死「中文」「zh-Hant」。紀錄檔、當機記錄、主控台的字不包。**改了、加了繁中的一句，英文（`packs/en/ui.json`）要一起補**，漏了 `check_strings.py` 會擋；`build/make_strings.py` 列出漏了哪幾句。前後會接上別的字的句子，英文自己留空白；兩句接在一起用 `joined()`。英文自己的說法：改寫 Rewrite、單頁 Single、對照 Facing、背景處理 Process in background、查字 Look up。沒包的由 `tests/check_strings.py` 擋，例外寫進它的 `ALLOW`。
- `build/make_dict.py`：產生 `build/out/dict.db`（不進 repo）。
- `build/make_key.html`：產生簽更新用的金鑰（雙擊打開，私鑰只貼到 GitHub 的 Secret `RELEASE_SIGNING_KEY`），已經做過，平常不用再碰；`build/release_key.sha256` 是那把公鑰的指紋。
- `build/make_icon.py`：畫 `ui/icon.ico`、`ui/touch.png`（進 repo）。書的頁面放到 iPad 主畫面、以及瀏覽器的分頁標籤用封面（`books.icon()`，網址 `/icon/<書號>-<簽名>.png`，不用配對的 cookie）。
- `build/pack.py`：PyInstaller 打包成資料夾版（只能在 Windows 跑），進入點是 `build/launch.py`。用到新的第三方東西要加進 `THIRD_PARTY.md` 與 `licenses/`，兩邊對不上會停下來。新的資料檔加在 `DATA`。
- `.github/workflows/build.yml`：每次推送都做：詞典與閱讀器 → 打包 → 在 Windows 上把 exe 真的跑一遍（`tests/test_windows.py`）→ 再用 `tests/test_windows_update.py` 真的更新到一份假的下一版、換回來 → 通過才上傳 artifact `graded-reader-windows`；另一個 job 在 Windows 上跑原本的檢查（Firefox）。`windows-shots` 是當時的螢幕與紀錄檔。三個 job 都過了才輪到 `release`。
- `build/make_reader.py`：從 calibre-web-foliate-mod 組出 `web/vendor/reader.js`（不進 repo，建置時產生）。要改閱讀器的接點只改這裡的替換表，每處要剛好命中 1 次。
- `build/make_fonts.py`：內建字型，下載固定版本、核對、換成 woff2 → `web/fonts/`（換好的 17 MB 直接放在 repo，打包不用再下載；只有換版本時才跑，跑完一起 commit；英文的正、斜、粗、粗斜各一檔，JetBrains Maple Mono 的斜體只留西文、中文用正的）。清單在 `web/reader/type.js` 的 `BUILTIN`，沒選過字型時用哪一種在 `FIRST`；舊設定每一種只換一次（`grType.font`＝換到第幾次，換預設時 `LAST` 加一、舊的那種寫進 `was`），使用者選過「不指定」就不再換。
- `build/make_old.py`：把 `web/`、`ui/` 的程式轉一份給 iOS 16.4 以前的瀏覽器（`web-old/`，不進 repo，要 esbuild）。用哪一份由 `web/boot.js` 在瀏覽器裡測，補缺的功能也在那裡。頁面程式不要用正規表示式往回看、不要在最外層 `await`、不要把 `:focus-visible`／`:has()` 這類新選擇器交給 `matches()`、`querySelector()`（舊的 Safari 會丟例外），轉的時候會停下來。
- `web/`：頁面。每一頁都由 `boot.js` 載入（`<script src="/web/boot.js" data-main="…">`），不要直接寫 `type="module"`。`index.html`＋`shelf.js`＝選書頁（網址 `/`）：我的書架、全部書籍（兩區都是 `shelf.js` 的 `part()`：標題按了折疊、照列數分頁，折疊與每頁幾列存在 `shelf_fold`／`shelf_rows`、`library_fold`／`library_rows`，每台裝置各記各的；`first`＝這一頁的第一本，視窗變寬變窄時停在它附近；搜尋時折著的也打開）、搜尋、語言、排序（三個都管兩區）、開檔與拖曳。整頁共用一套格線（`gr-cols`＝幾本書寬、`gr-half`＝一本書分兩格），`tests/check_pages.py` 會量每個按鈕在不在格線上；`program.js`＝選書頁的〔設定〕對話框，分語言、一般、書庫、模型、資料、關於六類（`gr-ui.js` 的 `sides()`；其他裝置只看得到兩三段，不分類），網址 `/#set=model` 直接打開那一類。
  `models.js`＝模型來源的清單與編輯，`cost.js`＝估一本書多少錢（沒做過用粗估，做過夠多字改用實際比例）。
  `setup.*`＝第一次使用四步（網址 `/setup`，`setup_done` 是 false 時 `/` 會轉過來）；`sources.js`＝書庫、模型、下載的欄位，跟〔設定〕共用；`tips.js`＝操作說明（第一次開書出現一次，`tips_seen`）；`live.js`＝SSE 連線，每一頁都要用它，小程式靠它知道還有沒有頁面開著。
  `read.html`＋`read.js`＝閱讀頁（網址 `/read/<書號>`），`reader/` 是模組：
  - `web/hanzi.js`：簡體、繁體三選一（設定 `script`：as／hant／hans，每台裝置各記各的），**只改顯示**：存的、送給小程式的都是原本的字。書的內文在 `convertDoc()` 換（中文書才換，本來就是那一種就不動），原本的字用 `rawOf()`、位置用 `shownAt()`／`rawAt()` 互換，所以段落身分不變；要顯示的翻譯過 `homeText()`、詞典過 `dictText()`、書的句子過 `bookText()`。轉換表是 `web/vendor/opencc.js`（`make_reader.py` 產生），用到才載。
  - `paras.js`：哪些算一段、段落文字與節點的對應。註腳號碼不算進文字。
  - `position.js`：段落換成改寫版的 DOM（`<p><gr-p><gr-s>…</gr-p><gr-o>原本內容</gr-o></p>`），畫面位置與原文 CFI 互換。
  - `hover.js`：滑鼠移到的句子標底色（設定 `hover_sentence`），不是真的選取；對照時左右同一句一起標。
  - `marks.js`：改寫的句子把原文的斜體、粗體套回去（`<gr-f>`），做法要跟 `newbook.py` 的 `_marks()` 一樣，改一邊就改另一邊；看的是瀏覽器算出來的樣子，中文不套。句子裡因此不只一個文字節點，**要拿整句的字用 `madeText()`，不要讀 `firstChild.data`**。
  - `bridge.js`：接上閱讀器；換段落一律走 `change()`，它會停在原本的字。
  - `counter.js`：最下面的進度（刻度尺與頁數）。閱讀器每次更新百分比就呼叫 `show()`；看過的章節用真的頁數，沒看過的先照檔案大小估（總頁數前面寫 `≈`），字型、視窗、模式一變（`key`）全部重來。停下來 1.2 秒後 `work()` 用 `measure.js` 在背景一章一章排過，全部排完一次換成真的；改寫、翻譯還沒做完的章節（`loose`）照樣寫 `≈`，做完了再排一次。閱讀器自己的滑桿藏起來（照檔案大小走，測試讀的是它），看得到的那支照頁數，拖完用 `fractionOf()` 換算。`.cwfm-progress-wrap` 這個名稱要留著，閱讀器的滾輪會看它。
  - `measure.js`：看不見的框照閱讀器現在的樣式排一章、數頁數；對照用同一份 `Compare`（`Ghost`）從頭排到尾。閱讀器載入一章時多做的事（`make_reader.py` 的 `dressDoc`、`css`）要一起做，漏了頁數就不對；`agrees()` 拿畫面上這一章核對，差超過一頁就停用、繼續用估的。
  - `capital.js`：書用標籤包住的放大首字寫死大小（px、rem、x-large）時，章節載入時換成相對的，才會跟著內文變大；`make_reader.py` 的「首字的大小」與 `dressDoc` 兩處都要叫。
  - `hold.js`：手指按著上下兩條工具列時不自動收，全部放開才重新數（閱讀器自己只認滑鼠停在上面）。手指看 `touchstart`／`touchend`，不看 `pointerenter`：iOS 會模擬移入卻不移出。
  - `store.js`：呼叫 API；`saver()` 只送最新的一份，關頁面也送得完。
  - `flow.js`：改寫流程的大腦。每一段是「該顯示的樣子」就是 `fine(i)`；`swap(at)` 把準備好的全部換上；`state()` 算出圓點、光圈、文字。要改「什麼時候換」只改這裡。
  - `chapters.js`：各章切好的句子、各級改寫的存檔；`pages.js`：量目前頁與後面幾頁有哪些段落。
  - `bar.js`：工具列三組：模式〔單頁｜對照〕固定在最左；正中央是現在看的是什麼（單頁一顆選單，對照是左頁 ⇄ 右頁）；難度〔−〕級數〔＋〕在放改寫的那一頁上方，沒有顯示改寫就只剩狀態。`layOut()` 排位置，放不下時依 `fit()` 的順序收進面板。另有狀態面板、光圈、提示（只負責畫）；`input.js`：書頁點擊與快速鍵；點一下、點兩下、拖曳都在這裡分。手指還是滑鼠只看 `pointerdown`，iOS Safari 的 `click` 說不準。
  - `panel.js`：閱讀頁的設定面板。閱讀器照原本的樣子做好控制項，`arrange()` 搬進我們的分類、改名稱（`RENAME`）、加搜尋的別名（`ALSO`）；分類的理由與「想法 → 去處」表在 `docs/設定分類.md`，測試照那張表跑。沒搬到的會在主控台報錯。外觀是 `gr-ui.css` 的 `gr-dress`。
  - iPad 全螢幕時系統的時間與三個小圓點疊在最上面：讓開的高度是 `bridge.js` 的 `STATUS_PX`＝`read.css` 的 `--gr-status`，書的字用 `top()`／`room()` 讓開。左右點擊區蓋到字的提醒在 `setup.js` 的 `tooWide()`，留白由 `flow.blanks()` 量。
  - `type.js`：字的排版四組（單頁／對照 × 西文／中日韓，照文字分：書是 `type.book`、翻譯是 `type.home`，值是 en／zh），存在閱讀器設定的 `grType`，跟著設定檔。閱讀器的 `settings.fontSize` 這些只是「面板正在改的那一組」的工作區，套用與存檔前由 `sync()` 抄回去；要讀排版一律用 `type.of()`／`type.base()`。翻譯的段落標 `gr-zh`。單頁與對照互換時 `flow.dress()` 換樣式。
  - `setup.js`：面板裡我們自己的設定，放進 `panel.boxes` 的各分類，每一類各自〔還原〕。所有人讀同一個 `flow.settings` 物件，改數值一律走 `flow.tune()`、改左右走 `flow.setSide()`（存在 `sides`）、改難度走 `flow.setLevel()`；新設定加在 `NUMBERS`，範圍來自 `settings.py`；要邊調邊看畫面的用 `slide()`（滑桿＋數字，刻度尺是閱讀器的 `cwfmSliderMagnify`，經 `panel.ruler` 拿到），其他用 `number()`。
  - `compare.js`：對照模式。蓋在書上的一個 iframe（`read-compare`，在翻頁區與工具列下面），自己排頁；下面的書保持原文、`visibility:hidden`，只負責章節、樣式、CFI。位置是 `{b 第幾塊, n 第幾句}`；`fill(from, stop)` 排一頁，首字放大不交給瀏覽器排：`bigLetterOf()` 只讀書想要多大，`enlarge()` 換成自己的 `gr-big`、高度剛好整數行，`fitLetter()` 量字型真正的墨水範圍，讓字頭對齊第一行（使用者自選字型時首字也用那一種）（書的 `::first-letter` 一律用 `gr-plain` 關掉），`turn()` 翻頁，`report()` 替閱讀器發 `relocate`（書自己發的在捕獲階段擋掉），`range()` 透過 `bridge.coverWith` 變成「這一頁看得到哪裡」，所以書籤、進度、目錄不用另外處理。模式有四種：rewrite、zh、original 是單頁（最後選的記在設定 `single`，`flow.other`），compare 是對照。單頁中文跟改寫走同一套換段落的流程，只是種類是 zh。`flow.want`＝使用者選的模式，`flow.mode`＝現在的（窗寬不到 900 會先退回單頁）。畫的內容一律用 `flow.outOf(i)`，不直接讀存檔。左右各放什麼看設定 `compare_left`／`compare_right`（simple、original、zh），換邊一律走 `flow.setSides()`。
  - `flow.kinds`＝畫面上有哪幾種要等模型（simple、zh），`wanted／fine／ready／pending／outOf` 都可以帶種類。哪一種在這一頁先齊就先亮綠圈、先換。左右是改寫和中文時，改寫還沒好的段落先放原文（`readsOriginal`），不留白。
  - `tongue.js`：這本書的語言怎麼找字（`wordsIn`）、句子之間要不要空格（`between`、`gapOf`）、大約幾個字。沒有空格的語言用瀏覽器的 `Intl.Segmenter`；法文 l’homme 的 l’ 由語言包的 `words.elide` 去掉。漢字的注音（`rt`、`rp`）不算進段落文字，`paras.js` 與 `paras.py` 一樣。直書的書閱讀器一律改成橫排。
  - `card.js`：查字卡片（單字、整句、選到的範圍），`place()` 決定放哪裡；`words.js`：點到的是哪個字。標記用 CSS Highlight，不動書的內容。
  - 左右是改寫和中文時看不到原文：點句子由 `card.sourceOf()` 帶出原文，放在中文那一句旁邊（查單字時是第二張卡片 `peek`；點兩下、點中文、點字與字中間是主卡片）。設定 `compare_source`；自動加入單詞本是 `auto_add`。
  - 左右翻頁區是蓋在書上的透明層，滑鼠移到字上時 `input.js` 的 `onHover` 會讓它讓開。
  - `web/words.*`＝單詞本（網址 `/words`）；移除的字在回收桶放 30 天（`KEEP_S`），〔復原〕一次退一步；熟練程度＝離「隔 35 天以上」還要連續記得幾次（`review.left()`）；〔到書裡看〕用閱讀器的 `#cfi=` 預覽，不動閱讀進度。`web/theme.js`：沒有閱讀器的頁面跟著上次閱讀的深淺，或固定淺色、深色（〔設定〕的「一般」，每個瀏覽器各記各的）。
  - `web/review.*`＝複習（網址 `/review`）；`web/letters.js`＝單字卡與短文的文字：預設照閱讀的（最近讀的那本用的設定檔，平常用對照就拿對照那兩組），〔文字〕改過的只記在設定 `review_type`（每台裝置各記各的，沒改的那幾項繼續跟著閱讀），**不能寫回 `reader`**；`firstLook()` 是閱讀器第一次預設的另一份，mod 改了要跟著改，`tests/test_story.py` 會比；`web/say.js`＝唸出來、在句子裡標字，卡片、單詞本、複習共用；`web/prep.js`＝背景處理的狀態文字與設定列；`web/lan.js`＝〔其他裝置〕對話框；`web/pair.*`＝配對頁。
  - `reader/together.js`：同一本書在別的地方也讀過時問要不要跳過去，沒回答前不存舊位置。位置存檔帶 `by`（哪一頁存的）。
  - 對照頁抄的是書那一頁的樣式：閱讀器每次換樣式都發 `gr:styled`，收到就重抄（上傳的字型比書晚拿到，那時不會存設定）。翻頁的箭頭重心停在留白正中央（`flow.arrowAt()` 給留白、`bridge.js` 的 `lean()` 算重心偏多少、`arrowX()` 對齊像素並讓左右對稱）、最寬占比較窄那一邊的一半（`arrow()`），跟點擊區多寬無關。
  - 換的時機：翻頁（`renderer.next/prev` 包了一層）、跳轉（`renderer.goTo`）、章節載入（排版之前 `place()`）都在畫面畫出來之前換好；停在這一頁時只有使用者點了才換。
  - 捲動模式：停下來 0.4 秒才換畫面外的段落，看得到的不動。閱讀器報的位置可能是捲動前的，要停在哪裡一律自己給 `at`。
- `ui/`：設計系統，規則見 `docs/設計系統.md`。**改任何畫面之前先讀它**：頁面只能決定元件放在哪裡、多寬；間距、字級、顏色覺得不對就改 `gr-ui.css`（所有頁面一起變），不能在頁面補一行。做完先跑 `tests/check_design.py`，再跑 `tests/check_pages.py`，Actions 兩支都會擋。
- `model-test/`：挑模型用的測試；改寫提示詞以 `model_test.ps1` 的 `$SystemTpl`、`$Levels` 為起點。

## 頁面怎麼跟改寫講話
1. `POST /api/text/split {texts}` → 每段的 `key`、句子位置、要不要改寫。
2. `GET /api/events?client=<id>`（SSE）：`hello`（完整狀態）、`engine`、`progress`（done／sentences＝光圈，ahead＝備好幾頁，eta_s）、`para`（一段好了，`out` 每句一格，null＝漏句顯示原文）、`batch`、`failed`。
3. 每次翻頁 `PUT /api/rewrite/plan {client, book_id, title, level, show, before, paras:[{text, chapter}], pages:[[段落編號…]…], now}`：`pages[0]`＝目前頁，往後給到存量那麼多頁；`now`＝跳頁或換難度，不等停留時間；`show`＝`["simple","zh"]` 裡要哪幾種（沒給＝只要改寫）。中文的 `level` 一律是 `ZH`，`progress` 的光圈把兩種都算進去、失敗分成 `failed` 與 `failed_zh`。
4. 已經有的用 `POST /api/rewrite/get {keys, level}` 拿；`POST /api/rewrite/redo {keys, level, kind}` 重新改寫或重試。

## 開發
```
pip install -r requirements-dev.txt
git clone --depth 1 https://github.com/skywind3000/ECDICT ../src/ecdict
git clone --depth 1 https://github.com/cmusphinx/cmudict ../src/cmudict
python3 build/make_dict.py ../src/ecdict ../src/cmudict     # 約 12 秒；FORMAT 變了要重建
git clone --depth 1 https://github.com/bgtsai/calibre-web-foliate-mod ../calibre-web-foliate-mod
python3 build/make_reader.py ../calibre-web-foliate-mod     # 閱讀器，mod 改版時連 MOD_REF 一起換
python3 build/make_old.py <esbuild>                          # 舊 iPad 用的一份，平常可以不做
python3 -m graded_reader --data /tmp/gr                     # 跟使用者雙擊一樣（會開瀏覽器，加 --quiet 不開）
```
測試：`tests/test_update.py`（自動更新整個跑一次：假的打包好的程式、自己的金鑰、換檔、換回舊版，各約 15 秒；`--mutants` 約 2 分鐘；要 `pip install cryptography`，只能在 Linux 跑）、`tests/check_strings.py`（介面文字都包了沒、假的母語開起來都換了，1 秒；`--mutants` 約 10 秒）、`tests/test_packs.py`（語言包，1 秒；`--mutants` 約 10 秒）、`tests/test_langs.py`（每本書自己的語言：假的三級語言跟英文書放一起，各約 8 秒；`--mutants` 約 2 分鐘）、`tests/test_getpack.py`（安裝語言包、換母語，不會連到外面，各約 10 秒；`--mutants` 約 1 分鐘）、`tests/test_tongues.py`（自帶的英、法、日文書 × 繁中、英文母語，各約 40 秒；`--mutants` 約 5 分鐘）、`tests/test_menu.py`（自己做的下拉選單、〔設定〕六類、深淺色，各約 15 秒；`--mutants` 約 2 分鐘）、`tests/test_script.py`（簡體繁體，各約 20 秒；`--mutants` 約 2 分鐘）、`tests/test_prompts.py`（提示詞，後端約 15 秒、各瀏覽器約 10 秒；`--mutants` 約 3 分鐘）、`tests/test_sources.py`（模型來源與外部 API，用 `fake_api.py`，不會連到外面，後端約 25 秒、各瀏覽器約 10 秒；`--mutants` 約 5 分鐘）、`tests/test_safety.py`（顯示卡記憶體、斷線、當機記錄，用假的顯示卡，約 25 秒；`--mutants` 約 4 分鐘）、`tests/test_backend.py`（加 `--mutants` 跑反證）、`tests/test_rewrite.py`（改寫引擎，用 `fake_llama.py`；`--mutants` 約 3 分半，`ONLY="名稱|名稱"` 只跑幾個；`--real <llama-server> <gguf>` 用真的跑，小模型用 ggml-org/models 的 stories260K）、`tests/test_position.py`（閱讀頁的位置，三種瀏覽器各約 45 秒；`--mutants` 約 8 分鐘，第一條是什麼都沒壞的對照）、`tests/test_flow.py`（閱讀頁的改寫流程，用 `fake_llama.py`，各約 1 分鐘；`--mutants` 約 11 分鐘、只用第一種引擎；`--shots 資料夾` 留截圖）、`tests/test_words.py`（查字卡片與單詞本，各約 30 秒；`--mutants` 約 5 分鐘）、`tests/test_compare.py`（對照模式，各約 45 秒；`--mutants` 約 7 分鐘）、`tests/test_counter.py`（最下面的進度與頁數、背景算的跟真的一頁一頁翻完一樣，各約 2 分半；`--mutants` 約 25 分鐘）、`tests/test_heading.py`（目錄號碼、首字大小、資料庫第 16 步，各約 20 秒；`--mutants` 約 3 分鐘）、`tests/test_hold.py`（按著工具列不收，各約 50 秒；`--mutants` 約 5 分鐘）、`tests/test_zh.py`（對照的中文，各約 30 秒；`--mutants` 約 5 分鐘）、`tests/test_shelf.py`（選書頁、程式設定、「改寫」分組，各約 20 秒；`--mutants` 約 6 分鐘）、`tests/test_panel.py`（設定面板：分類、四組排版、舊設定搬移，各約 30 秒；`--mutants` 約 7 分鐘）、`tests/test_setup.py`（第一次使用、操作說明、頁面上的通知，各約 12 秒；`--mutants` 約 2 分鐘）、`tests/test_place.py`（資料放哪裡，約 3 秒；`--mutants` 約 1 分半）、`tests/test_desktop.py`（只開一份、自動結束、通知、下載，約 10 秒；`--mutants` 約 1 分半）、`tests/test_prep.py`（背景處理，各約 12 秒；`--mutants` 約 2 分鐘；`--books <解開的 EPUB 資料夾>` 拿真的書比段落）、`tests/test_peek.py`（書卡上收起來的資訊、浮出的卡片，各約 15 秒；`--mutants` 約 4 分鐘）、`tests/test_teller.py`（書架標題旁的模型狀態，各約 8 秒；`--mutants` 約 2 分鐘）、`tests/test_usual.py`（通用設定與舊資料升級，各約 18 秒；`--mutants` 約 4 分鐘）、`tests/test_grade.py`（原文分級，各約 5 秒；`--texts 資料夾` 印出每本的分數，調界線用）、`tests/test_newbook.py`（另存成 EPUB，各約 3 秒；`--mutants` 約 20 秒；`--books <解開的 EPUB 資料夾…>` 拿真的書整本換過一次）、`tests/test_marks.py`（閱讀頁的斜體，各約 5 秒；`--mutants` 約 1 分鐘）、`tests/test_made.py`（引號、刪掉做好的、書架上選難度，各約 20 秒；`--mutants` 約 4 分鐘）、`tests/test_names.py`（人名表，各約 20 秒；`--mutants` 約 5 分鐘）、`tests/test_review.py`（複習與單詞本的選取，各約 8 秒；`--mutants` 約 1 分半）、`tests/test_story.py`（複習短文與舊資料升級，加 `--no-pages` 只測後端約 15 秒、`--pages` 只測頁面各約 15 秒；`--mutants` 約 6 分鐘，`--pages --mutants` 是頁面的約 4 分鐘）、`tests/test_lan.py`（其他裝置，各約 25 秒；`--mutants` 約 5 分鐘）、`tests/old_webkit.py`（舊 iPad，要舊版 WebKit，準備方法寫在 `tests/old_webkit.js` 開頭；改了 `web/` 的寫法就跑）、`tests/test_browser_guard.py`（三種瀏覽器）、`tests/test_pane.py`（選中那一格的玻璃，看像素，三種瀏覽器共約 15 秒；`--mutants` 約 1 分鐘）、`tests/check_ui.py`（改過 `ui/` 才要跑）、`tests/check_design.py`（頁面有沒有照設計系統，只看程式碼，1 秒；`--mutants`）、`tests/check_pages.py`（介面自檢，加 `--lang en`、`--lang long` 換母語再看一次，各約 3 分鐘；`ONLY="設定 關於|閱讀的設定"` 只看這樣開頭的幾頁：每個真的頁面 × 電腦、平板、手機 × 深淺，約 1 分半；`--shots 資料夾`、`--mutants`；使用者看出來的問題都加成一條規則，改了任何畫面就跑）、`tests/test_windows.py`（打包好的 exe，只在 Actions 跑，約 3 分鐘；從外面按選單、選檔視窗，程式裡沒有為了測試加的東西）。
在 Windows 上跑原本的檢查要設 `FAKE_LLAMA`（用 PyInstaller 把 `fake_llama.py` 包成 exe 的資料夾），測試讀寫檔一定要寫 `encoding`。
`tests/readme_shots.py <公版書純文字的資料夾>`：重拍 README 的截圖（`docs/images/`，兩種語言各三張），第一章的改寫與翻譯寫在 `tests/readme_text.json`；改了書架或閱讀頁的樣子就重拍。README 有英文 `README.md`、繁中 `README.zh-TW.md` 兩份，逐段對應，改一份就改另一份；第三方的東西要跟 `THIRD_PARTY.md` 對得上。
新的 Playwright 要先 `python3 -m playwright install firefox webkit`。

書的內文、改寫紀錄、單詞本都只留在使用者電腦，不進 repo，測試只用公版書。
