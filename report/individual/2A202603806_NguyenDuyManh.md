# Báo cáo cá nhân Day18 Track3: Memory Systems for AI Agent

## Thông tin và cách tái hiện

Họ và tên: Nguyễn Duy Mạnh  
MSSV: `2A202603806`  
Link repo: `https://github.com/hnamyud/K5-L3B-Track3-Day18-NguyenDuyManh-2A202603806-MemorySystems4Agent`  
Commit code đã chạy kiểm chứng: `52cbc64` (CP1 đến CP4) và `111b3b1` (CP5: test cá nhân, log và báo cáo).  
Môi trường chạy thực tế: Windows, PowerShell, `Python 3.11.7`, `pytest 9.0.3`.

Từ thư mục gốc của repo, có thể chạy lại toàn bộ kiểm tra và benchmark bằng các lệnh sau:

```powershell
python lab/tools/check_frozen.py
python lab/tools/test_lab.py lab/tests/autograder -q 2>&1 | Set-Content -Encoding utf8 lab/results/pytest-core.txt
python lab/tools/test_lab.py lab/tests/student -q 2>&1 | Set-Content -Encoding utf8 lab/results/pytest-student.txt
python lab/src/benchmark.py 2>&1 | Set-Content -Encoding utf8 lab/results/benchmark.txt
python lab/tools/test_lab.py -q
```

## Thiết kế CP1 đến CP3

### Kiến trúc 3 lớp memory

Hệ thống tách bộ nhớ thành 3 lớp riêng cho từng mục đích sử dụng.

Lớp thứ nhất là bộ nhớ ngắn hạn trong phiên (within-session). `BaselineAgent` (`lab/src/agent_baseline.py`) chỉ dùng lớp này thông qua `self.sessions`, lưu toàn bộ lịch sử tin nhắn theo `thread_id` trên RAM và không ghi file `User.md`.

Lớp thứ hai là hồ sơ bền vững trên đĩa (`User.md`), cài đặt ở `UserProfileStore` (`lab/src/memory_store.py`). Mỗi user có một file riêng lưu các fact ổn định theo 8 trường gợi ý trong `PROFILE_FIELDS` (`Tên`, `Nơi ở hiện tại`, `Nghề nghiệp hiện tại`, `Style trả lời mong muốn`, `Mối quan tâm kỹ thuật`, `Đồ uống yêu thích`, `Món ăn yêu thích`, `Thú cưng`). Hai hàm `read_facts()` và `upsert_facts()` đọc rồi ghi đè trực tiếp các trường bị thay đổi như nơi ở hay nghề nghiệp, tránh giữ song song cả dữ liệu cũ lẫn mới trong hồ sơ.

Lớp thứ ba là compact memory, cài đặt ở `CompactMemoryManager` và `summarize_messages()` (`lab/src/memory_store.py`). Khi tổng số token ước lượng của `summary` cộng với danh sách `messages` vượt `threshold_tokens` và số tin nhắn lớn hơn `keep_messages`, manager giữ nguyên `keep_messages` tin nhắn gần nhất. Phần lịch sử cũ được gộp cùng `summary` trước đó để nén lại, trong đó các câu chứa fact ổn định được ưu tiên giữ trước để không bị trôi sau nhiều lần nén, còn biến đếm `compactions` chỉ tăng cho đúng thread vừa nén.

### Estimator, trích xuất fact và bảo vệ đường dẫn

Hàm `estimate_tokens(text)` trong `lab/src/memory_store.py` được dùng chung ở `BaselineAgent`, `AdvancedAgent` và `CompactMemoryManager`. Chuỗi rỗng hoặc chỉ có khoảng trắng trả về `0`, chuỗi có nội dung trả về `max(1, ceil(len(text.strip()) / 4))`.

Ở phần trích xuất, `extract_profile_updates(message)` dùng sẵn `normalize_text`, `split_sentences` và `find_known_locations` từ `vi_text.py`. Hàm bỏ qua câu hỏi qua `_is_question()`, tách câu thành các mệnh đề nhỏ qua `_split_clauses()` để phân biệt vế phủ định với vế khẳng định (ví dụ với câu `"không còn ở Đà Nẵng, giờ chuyển sang sống ở Huế"`, hệ thống bỏ vế phủ định và chỉ lấy `"Huế"`). Các mẫu nhiễu như địa điểm đi họp (`"chỉ là nơi đi họp"`, `"bay ra"`), câu đùa (`"chỉ là câu đùa"`) hay cảnh báo ví dụ cũ (`"ví dụ cũ"`, `"đừng lấy"`) cũng bị lọc trước khi ghi vào hồ sơ.

Về cô lập dữ liệu và an toàn đường dẫn, `_sanitize_user_id()` cùng `UserProfileStore.path_for()` ném `ValueError` nếu `user_id` chứa `..`, `/`, `\`, `:` hoặc ký tự null, đồng thời đối chiếu `candidate.resolve().is_relative_to(root_dir.resolve())` để chặn path traversal. Trong `AdvancedAgent`, mỗi thread được gắn thêm tiền tố user theo dạng `user_id::thread_id` (`_scoped_thread_key`) trước khi đưa vào `CompactMemoryManager`, nên hai user khác nhau sẽ không bị lẫn lịch sử hay summary dù dùng chung tên `thread_id`.

## Hai bảng benchmark CP4

Hai bảng dưới đây lấy trực tiếp từ kết quả chạy `python lab/src/benchmark.py` (lưu tại `lab/results/benchmark.txt`).

### Standard Benchmark (10 conversations, 101 turns, 14 recall questions)

| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
|---|---:|---:|---:|---:|---:|---:|
| Baseline | 3308 | 14901 | 0.00 | 1.50 | 0 | 0 |
| Advanced | 3074 | 23151 | 1.00 | 5.00 | 493 | 0 |

### Long-Context Stress Benchmark (1 conversation, 16 turns, 3 recall questions)

| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
|---|---:|---:|---:|---:|---:|---:|
| Baseline | 2734 | 22309 | 0.00 | 1.50 | 0 | 0 |
| Advanced | 2747 | 8115 | 1.00 | 5.00 | 328 | 7 |

### Giao thức đo và công thức chỉ số

Hàm `recall_points` trong `lab/src/benchmark.py` chuẩn hóa cả câu trả lời và danh sách `expected_contains` về Unicode `NFC` rồi `casefold()`. Câu trả lời chứa đủ mọi chuỗi kỳ vọng nhận `1.0`, khớp một phần nhận `0.5`, không khớp hoặc danh sách kỳ vọng rỗng nhận `0.0`. Danh sách `expected_contains` chỉ đi vào bước chấm điểm, không truyền vào agent.

Hàm `heuristic_quality` chấm trên thang `0.0` đến `5.0`:
- Câu trả lời rỗng nhận `0.0`.
- Độ phủ fact tính bằng `3.5 * recall_points(answer, expected)` (từ `0.0` đến `3.5`).
- Độ dài câu trả lời nhận `1.0` nếu nằm trong đoạn `12 <= len(answer) <= 350`, ngược lại nhận `0.5`.
- Dấu kết câu nhận `0.5` nếu kết thúc bằng `.`, `!`, `?`, ngược lại nhận `0.25`.
- Tổng điểm được chặn trong `[0.0, 5.0]` và làm tròn 2 chữ số thập phân.

Trong mỗi suite, các câu `recall_questions` được hỏi ngay sau khi chạy xong toàn bộ `turns` của từng conversation, mỗi câu dùng một `thread_id` mới hoàn toàn (`conv-recall-<idx>-<q>`). Các chỉ số `Agent tokens only`, `Prompt tokens processed` và `Compactions` cộng gộp trên cả training thread lẫn recall thread. Mỗi suite chạy trong một `tempfile.TemporaryDirectory` riêng qua `dataclasses.replace(config, state_dir=...)` để trạng thái luôn sạch. Khi chạy `python lab/src/benchmark.py` hai lần độc lập, số liệu ở tất cả các cột đều trùng khớp 100%.

## Phân tích và test CP5

### Phân tích kết quả và trade-off

`BaselineAgent` đạt `0.00` điểm recall chéo phiên ở cả hai suite vì toàn bộ lịch sử chỉ giữ trên RAM theo từng thread. `AdvancedAgent` đọc lại `User.md` từ đĩa nên đạt `1.00` ở cả Standard lẫn Stress, kể cả khi khởi tạo một instance hoàn toàn mới từ cùng `state_dir`.

Hai cột token phản ánh hai góc nhìn khác nhau. `Agent tokens only` chỉ tính nội dung `user + assistant` của mỗi lượt đúng một lần, nên hai agent xấp xỉ nhau (`3308` so với `3074` ở Standard; `2734` so với `2747` ở Stress). Trong khi đó, `Prompt tokens processed` cộng toàn bộ ngữ cảnh phải nạp lại ở mỗi lượt, nên sẽ tăng rất nhanh theo độ dài hội thoại nếu lịch sử không được nén.

Ở bộ Standard, mỗi conversation chỉ dài 10 lượt ngắn nên chưa chạm ngưỡng `600` tokens (`Compactions = 0`). Vì `AdvancedAgent` phải nạp thêm `User.md` (`493 bytes`) vào mọi lượt, `Prompt tokens processed` của nó lên tới `23151`, cao hơn mức `14901` của `BaselineAgent` (+55.4%). Đây là chi phí nền phải trả khi gắn persistent profile cho các cuộc hội thoại ngắn.

Ngược lại, ở bộ Stress gồm 16 lượt rất dài, `AdvancedAgent` kích hoạt 7 lần compact, giữ lại `keep_messages = 4` tin nhắn gần nhất kèm phần `summary` ngắn. Nhờ đó `Prompt tokens processed` giảm từ `22309` xuống còn `8115` (giảm 63.6%) trong khi vẫn giữ `Cross-session recall = 1.00`.

Kích thước `User.md` tăng thêm `493 bytes` ở Standard và `328 bytes` ở Stress. Nếu lưu theo kiểu nối đuôi (append-only) mà không ghi đè hoặc kiểm soát dung lượng, file hồ sơ sẽ phình dần theo thời gian và làm tăng prompt token ở mọi phiên sau. Bên cạnh đó, cách làm offline hiện tại vẫn có các giới hạn rõ ràng: extraction bằng regex có thể bỏ sót câu diễn đạt lạ hoặc ghi nhầm chi tiết tạm thời thành fact ổn định; summary khi nén nhiều lần sẽ lược bớt chi tiết nhỏ (như các con số lẻ trong bản tin) để giữ fact chính; `estimate_tokens` chỉ ước lượng theo độ dài chuỗi nên khác với hóa đơn API thực tế; `recall_points` so khớp chuỗi con chưa tự bắt được mâu thuẫn ngữ nghĩa (cần đi kèm assertion phủ định), còn `heuristic_quality` chỉ đo độ phủ từ khóa và hình thức câu, chưa đánh giá được chất lượng diễn đạt như một LLM thật.

### Test cá nhân và bằng chứng chạy thật

File `lab/tests/student/test_agents.py` gồm 4 test bắt buộc (`test_user_markdown_read_write_edit`, `test_compact_trigger`, `test_cross_session_recall`, `test_compact_reduces_prompt_load_on_long_thread`) đều dùng `tmp_path` cô lập, cộng thêm 2 test ngoài dataset:
- `test_off_dataset_correction_and_noise_isolation`: dùng tên, địa danh và nghề hoàn toàn mới (`Trần Minh Huy`, `Cần Thơ` đổi sang `Đà Lạt`, `data analyst` đổi sang `data engineer`, nhiễu `Singapore` và `scrum master`), kiểm tra cả chiều có mặt fact mới, chiều không xuất hiện fact cũ và tách biệt giữa `user_x` với `user_y`.
- `test_path_traversal_rejected_and_unicode_nfd_recall`: kiểm tra việc từ chối `../escape`, `..\\escape`, `C:/Windows/win.ini` và kiểm tra `recall_points` với chuỗi tiếng Việt mã hóa Unicode NFD.

Kết quả từ các file log chạy thật:
- `lab/results/pytest-core.txt`: `27 passed in 0.68s`
- `lab/results/pytest-student.txt`: `8 passed in 0.54s` (6 test trong `test_agents.py` và 2 test bonus trong `test_bonus.py`)
- `lab/results/pytest-bonus.txt`: `2 passed in 0.16s`
- Chạy gộp toàn bộ (`python lab/tools/test_lab.py -q`): `55 passed in 3.01s`
- Kiểm tra file khóa (`python lab/tools/check_frozen.py`): `FROZEN OK: 39/39 protected files match.`

### Hai lỗi thực tế đã tìm được và sửa

Lỗi thứ nhất xảy ra ở `conv-03` khi chạy benchmark lần đầu. Ban đầu `_split_clauses` trong `lab/src/memory_store.py` tách chuỗi bằng `\s+(?:chứ|nhưng|còn)\s+`, vô tình cắt đôi cụm `"không còn ở Đà Nẵng"` thành `"không"` và `"ở Đà Nẵng"`. Mệnh đề sau bị mất chữ `"không"` nên hàm trích xuất tưởng là câu khẳng định và ghi đè nơi ở từ `Huế` ngược về `Đà Nẵng`, kéo điểm Standard recall xuống `0.93`. Cách sửa là đổi regex tách chữ `"còn"` thành `(?<!không)(?<!chưa)\s+còn\s+` để giữ nguyên cụm phủ định. Sau khi sửa, Standard recall tăng lên `1.00` và 27/27 test autograder đều pass.

Lỗi thứ hai lộ ra ngay khi viết test ngoài dataset `test_cross_session_recall`. Câu `"Hiện tại mình đang sống ở Cần Thơ và làm data engineer."` không trích được `data engineer` vì `_extract_profession` chưa nhận mẫu `và\s+làm`. Sau khi bổ sung `và\s+làm` vào danh sách pattern của `_extract_profession`, chạy lại `pytest-student.txt` chuyển từ `1 failed, 5 passed` sang `6 passed in 0.38s`.

## Bonus và tự đánh giá

Bài nộp thực hiện hai phần bonus offline là B1 (confidence threshold) và B2 (memory decay có kiểm soát), không thực hiện B3 (live mode) để giữ toàn bộ quy trình kiểm chứng không phụ thuộc API key. Log chạy riêng cho phần bonus lưu tại `lab/results/pytest-bonus.txt` (`2 passed in 0.16s`), tái hiện bằng lệnh `python lab/tools/test_lab.py lab/tests/student/test_bonus.py -v`.

Với B1 (confidence threshold), hàm `extract_profile_updates_with_confidence()` trong `lab/src/memory_store.py` gán điểm tin cậy cho từng câu khẳng định (`0.95` cho câu đính chính rõ ràng, `0.90` cho khẳng định thông thường, và `0.45` cho câu suy đoán chứa các dấu hiệu như `"có lẽ"`, `"đang tính"`, `"chưa chắc"`). `AdvancedAgent` lọc theo `config.confidence_threshold` (`0.7`) trước khi ghi vào `User.md` và trả về các ứng viên bị lọc trong `filtered_low_confidence`. Trong test đối chứng `test_bonus_b1_confidence_threshold_before_after`, khi đặt ngưỡng `0.0` (trước), các câu suy đoán như `"Có lẽ mình sẽ chuyển sang sống ở Nha Trang."` và `"Mình đang tính chuyển sang làm product manager."` ghi đè làm sai hồ sơ; khi bật ngưỡng `0.7` (sau), hai câu này bị chặn, hồ sơ giữ đúng `Huế` và `backend engineer`, còn câu đính chính chắc chắn (`0.95`) vẫn cập nhật sang `Đà Lạt`. Rủi ro của cơ chế này là có thể bỏ sót thông tin thật nếu người dùng có thói quen nói giảm nói tránh.

Với B2 (memory decay có kiểm soát), `MemoryDecayController` trong `lab/src/memory_store.py` và `AdvancedAgent.apply_memory_decay()` theo dõi lượt cập nhật gần nhất (`last_seen_step`) cùng số lần lặp (`hits`) của từng trường hồ sơ, tính trọng số suy giảm xác định theo công thức `min(1.0, (0.5 ** (age / half_life_steps)) * (1.0 + 0.1 * min(hits - 1, 5)))`. Trong `test_bonus_b2_controlled_memory_decay_recency_and_protection` với `half_life_steps = 10.0`, `min_weight = 0.25` tại `current_step = 25`, trường `favorite_drink` không được nhắc lại từ lượt 1 rơi xuống dưới `0.25` và bị lược khỏi `User.md` (giảm dung lượng file), trong khi `location` được nhắc lại ở lượt 12 giữ trọng số trên ngưỡng nên vẫn được nhớ. Test cũng chạy đối chứng trường hợp không đặt `protected_fields`: khi đó cả trường ổn định như `name` cũng bị xóa sau thời gian dài không nhắc lại. Điều này cho thấy decay giúp chặn phình to hồ sơ và loại bỏ sở thích lỗi thời, nhưng cần danh sách trường được bảo vệ để tránh quên nhầm thông tin định danh còn đúng.

| Mã | Tiêu chí | Tự chấm | Bằng chứng |
|---|---|---:|---|
| C1 | Estimator dùng chung, ổn định | 5/5 | `estimate_tokens` trong `lab/src/memory_store.py`, `cp1` pass |
| C2 | CRUD hồ sơ và bảo vệ đường dẫn | 10/10 | `UserProfileStore`, test CRUD/isolation/path traversal pass |
| C3 | Compact memory có tác dụng | 15/15 | `CompactMemoryManager`, `summarize_messages`, repeated compaction pass, giảm 63.6% prompt ở Stress |
| C4 | Baseline và counter | 10/10 | `BaselineAgent`, nhớ cùng thread, quên thread mới, `cp2` pass |
| C5 | Persistent recall qua instance mới | 15/15 | `AdvancedAgent`, đọc lại `User.md` sau restart, `cp3` pass |
| C6 | Correction, lọc nhiễu, tách user | 10/10 | Ghi đè fact sạch, negative assertions pass cả autograder và off-dataset test |
| C7 | Định nghĩa 6 chỉ số | 10/10 | `recall_points`, `heuristic_quality`, đủ 6 cột trong `benchmark.py` |
| C8 | Giao thức benchmark thống nhất | 10/10 | Test `SpyAgent` pass, `TemporaryDirectory` cô lập, 2 lần chạy giống hệt nhau |
| C9 | Test cá nhân | 5/5 | 4 test cốt lõi + 2 test ngoài dataset trong `lab/tests/student/test_agents.py`, pass đầy đủ |
| C10 | Báo cáo và bằng chứng | 10/10 | Báo cáo đầy đủ + các file log thật trong `lab/results/` + `FROZEN OK` |
| | Tổng bắt buộc | 100/100 | Đạt toàn bộ tiêu chí bắt buộc |
| B1 | Confidence threshold có tác dụng | 3/3 | `extract_profile_updates_with_confidence`, test trước/sau `0.0` vs `0.7` trong `pytest-bonus.txt` |
| B2 | Memory decay có kiểm soát | 3/3 | `MemoryDecayController`, `apply_memory_decay`, test xác định + phân tích rủi ro quên fact ổn định |
| B3 | Live mode | 0/4 | Không thực hiện |
| | Tổng bonus | 6/10 | Ghi riêng, không bù phần bắt buộc |

## AI, tài liệu tham khảo và khó khăn

Trong quá trình làm bài có sử dụng trợ lý AI (Antigravity / Gemini) để phân tích các yêu cầu trong rubric, rà soát regex xử lý câu đính chính tiếng Việt, gợi ý ca test ngoài dataset và biên tập câu chữ báo cáo cho gọn hơn. Toàn bộ code và số liệu đều được chạy kiểm chứng trực tiếp trên máy bằng `check_frozen.py`, `pytest` và chạy `benchmark.py` hai lần.

Tài liệu tham khảo sử dụng trực tiếp từ repo đề bài: `docs/contracts.md`, `docs/CHECKPOINTS.md`, `docs/RUBRIC.md`, `docs/RULES.md`, `docs/student_guide.md` và `lab/src/vi_text.py`.

Phần tốn thời gian nhất khi triển khai là xử lý các câu đính chính tiếng Việt có hai vế trái ngược nhau (như `"giờ ở Huế chứ không còn ở Đà Nẵng"`) và lọc nhiễu mà không viết luật cứng theo câu chữ dataset. Việc lưu `User.md` theo dạng key-value bám `PROFILE_FIELDS` kết hợp tách mệnh đề có kiểm tra phủ định giúp ghi đè sạch fact cũ khi người dùng cập nhật thông tin. Với `summarize_messages`, thiết kế ưu tiên giữ các câu chứa fact ổn định trước các câu bối cảnh dài để vừa giữ được thông tin đầu thread sau nhiều lần nén, vừa giảm đáng kể lượng prompt token khi hội thoại kéo dài.
