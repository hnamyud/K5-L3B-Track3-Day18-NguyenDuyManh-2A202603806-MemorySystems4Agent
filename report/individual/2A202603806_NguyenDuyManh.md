# Báo cáo cá nhân — Day18 Track3: Memory Systems for AI Agent

## Thông tin và cách tái hiện

- **Họ và tên:** Nguyễn Duy Mạnh
- **MSSV:** `2A202603806`
- **Link repo:** `https://github.com/hnamyud/K5-L3B-Track3-Day18-NguyenDuyManh-2A202603806-MemorySystems4Agent`
- **Commit code đã chạy kiểm chứng:** `52cbc64` (CP1–CP4) và commit CP5 cập nhật test cá nhân, log và báo cáo này.
- **Môi trường thực tế:** Windows, PowerShell, `Python 3.11.7`, `pytest 9.0.3`.
- **Lệnh kiểm tra và tái hiện kết quả từ root repo:**

```powershell
python lab/tools/check_frozen.py
python lab/tools/test_lab.py lab/tests/autograder -q 2>&1 | Set-Content -Encoding utf8 lab/results/pytest-core.txt
python lab/tools/test_lab.py lab/tests/student -q 2>&1 | Set-Content -Encoding utf8 lab/results/pytest-student.txt
python lab/src/benchmark.py 2>&1 | Set-Content -Encoding utf8 lab/results/benchmark.txt
python lab/tools/test_lab.py -q
```

---

## Thiết kế CP1–CP3

### 1. Kiến trúc 3 lớp memory
Hệ thống tách rõ 3 lớp nhớ với vai trò độc lập thay vì gộp chung trong RAM:
1. **Short-term / Within-session memory:** Lưu trực tiếp các tin nhắn gần nhất trong từng `thread_id`.
   - `BaselineAgent` (`lab/src/agent_baseline.py`) chỉ dùng lớp này (`self.sessions`), giữ nguyên toàn bộ lịch sử thread và không tạo file `User.md`.
2. **Persistent profile memory (`User.md`):** Triển khai ở `UserProfileStore` (`lab/src/memory_store.py`), lưu các fact ổn định của từng user xuống đĩa theo cấu trúc Markdown dựa trên `PROFILE_FIELDS` (`Tên`, `Nơi ở hiện tại`, `Nghề nghiệp hiện tại`, `Style trả lời mong muốn`, `Mối quan tâm kỹ thuật`, `Đồ uống yêu thích`, `Món ăn yêu thích`, `Thú cưng`).
   - Helper `read_facts()` và `upsert_facts()` giúp ghi đè trực tiếp các trường thay đổi (như nơi ở, nghề nghiệp) để không giữ lại giá trị cũ gây mâu thuẫn.
3. **Compact memory:** Triển khai ở `CompactMemoryManager` và `summarize_messages()` (`lab/src/memory_store.py`). Khi tổng token (`summary + messages`) vượt `threshold_tokens` và số tin nhắn lớn hơn `keep_messages`, manager giữ nguyên vẹn `keep_messages` tin nhắn gần nhất, nén phần tin nhắn cũ kết hợp kế thừa `summary` trước đó (ưu tiên giữ các câu chứa fact ổn định để tránh mất thông tin sớm sau nhiều lần nén) và tăng `compactions` riêng cho đúng thread.

### 2. Estimator, trích xuất fact và cô lập bảo mật
- **Estimator dùng chung:** `estimate_tokens(text)` (`lab/src/memory_store.py`) trả `0` cho chuỗi rỗng/khoảng trắng và `max(1, ceil(len(text.strip()) / 4))` cho chuỗi có nội dung, dùng nhất quán ở cả `BaselineAgent`, `AdvancedAgent` và `CompactMemoryManager`.
- **Trích xuất fact, correction và lọc nhiễu:** `extract_profile_updates(message)` dùng `normalize_text`, `split_sentences`, `find_known_locations` từ `vi_text.py`:
  - Bỏ qua câu hỏi (`_is_question`).
  - Tách mệnh đề (`_split_clauses`) để tách vế phủ định khỏi vế khẳng định (ví dụ `"không còn ở Đà Nẵng, giờ chuyển sang sống ở Huế"` chỉ giữ `"Huế"`).
  - Bỏ qua các mẫu nhiễu như địa điểm đi họp/công tác (`"chỉ là nơi đi họp"`, `"bay ra"`), câu đùa (`"chỉ là câu đùa"`), và cảnh báo ví dụ cũ (`"ví dụ cũ"`, `"đừng lấy"`).
- **Bảo vệ đường dẫn và tách user/thread:**
  - `_sanitize_user_id()` và `UserProfileStore.path_for()` chặn các chuỗi chứa `..`, `/`, `\`, `:`, ký tự null bằng `ValueError`, đồng thời kiểm tra `candidate.resolve().is_relative_to(root_dir.resolve())` để ngăn path traversal.
  - `AdvancedAgent` dùng khóa `user_id::thread_id` (`_scoped_thread_key`) trong `CompactMemoryManager` để hai user không bao giờ dùng chung lịch sử hay summary ngay cả khi trùng `thread_id`.

---

## Hai bảng benchmark CP4

Kết quả chạy thật từ `python lab/src/benchmark.py` (lưu tại `lab/results/benchmark.txt`):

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
- **Chuẩn hóa recall (`recall_points` trong `lab/src/benchmark.py`):** Chuẩn hóa Unicode `NFC` + `casefold()` cho cả câu trả lời và `expected_contains`. Đủ mọi chuỗi kỳ vọng = `1.0`, khớp một phần = `0.5`, không khớp hoặc danh sách kỳ vọng rỗng = `0.0`. Agent không bao giờ được nhận `expected_contains`.
- **Công thức `heuristic_quality` (thang `0.0–5.0`):**
  - Câu trả lời rỗng: `0.0`.
  - Độ phủ fact: `3.5 * recall_points(answer, expected)` (`0.0` đến `3.5`).
  - Độ súc tích: `1.0` nếu `12 <= len(answer) <= 350`, ngược lại `0.5`.
  - Hoàn chỉnh câu: `0.5` nếu kết thúc bằng `.`, `!`, `?`, ngược lại `0.25`.
  - Tổng được chặn trong `[0.0, 5.0]` và làm tròn 2 chữ số thập phân.
- **Phạm vi cộng chỉ số & state sạch:** Sau mỗi conversation, các câu `recall_questions` được hỏi ngay lập tức trên từng `thread_id` mới hoàn toàn (`conv-recall-<idx>-<q>`). Tổng `Agent tokens only`, `Prompt tokens processed` và `Compactions` cộng trên toàn bộ training thread lẫn recall thread. Mỗi suite chạy trong `tempfile.TemporaryDirectory` riêng (`dataclasses.replace(config, state_dir=...)`) nên không dùng lại hồ sơ cũ.
- **Đối chiếu 2 lần chạy:** Chạy `python lab/src/benchmark.py` hai lần độc lập cho kết quả giống hệt nhau ở mọi cột.

---

## Phân tích và test CP5

### 1. Phân tích kết quả & Trade-off
- **Recall qua phiên và qua instance mới:** `BaselineAgent` đạt `0.00` recall chéo phiên ở cả 2 suite vì bộ nhớ chỉ nằm theo thread trên RAM. `AdvancedAgent` đọc lại `User.md` từ đĩa nên nhớ đúng `1.00` ở cả Standard và Stress, kể cả khi khởi tạo lại instance mới.
- **Sự khác biệt giữa `Agent tokens only` và `Prompt tokens processed`:** `Agent tokens only` chỉ cộng mỗi lượt `user + assistant` đúng một lần (xấp xỉ `3,074–3,308` ở Standard và `2,734–2,747` ở Stress). Ngược lại, `Prompt tokens processed` cộng toàn bộ ngữ cảnh phải nạp lại ở từng lượt nên tăng theo hàm bậc hai với chiều dài hội thoại nếu không nén.
- **Vì sao Advanced tốn prompt tokens hơn ở hội thoại ngắn (Standard)?** Trong Standard, mỗi conversation chỉ có 10 lượt ngắn nên chưa vượt ngưỡng `600` tokens (`Compactions = 0`). `AdvancedAgent` vẫn phải nạp thêm nội dung `User.md` (`493 bytes`) vào mọi lượt, khiến `Prompt tokens processed` tăng từ `14,901` (Baseline) lên `23,151` (+55.4%). Đây là chi phí cố định (overhead) của persistent profile khi hội thoại ngắn.
- **Compact memory phát huy tác dụng ở hội thoại dài (Stress):** Khi 16 lượt dài liên tiếp vượt ngưỡng, `AdvancedAgent` kích hoạt **7 lần compact**, giữ chỉ `keep_messages = 4` tin nhắn gần nhất cộng `summary` gọn, giúp `Prompt tokens processed` giảm từ `22,309` xuống `8,115` (**giảm 63.6%**) mà vẫn giữ `Cross-session recall = 1.00`.
- **Memory growth, rủi ro giữ sai fact và giới hạn offline:**
  - File `User.md` tăng `493 bytes` (Standard) và `328 bytes` (Stress). Nếu không kiểm soát hoặc lưu dạng append-only, file hồ sơ sẽ phình to theo thời gian và đội chi phí prompt ở mọi phiên sau.
  - Rủi ro lớn nhất của extraction theo heuristic/regex là gặp cách diễn đạt mới ngoài mẫu, hoặc ngược lại ghi nhầm thông tin tạm thời thành fact ổn định. Ngoài ra, summary khi nén mạnh sẽ bỏ bớt chi tiết nhỏ (ví dụ số liệu cụ thể của tin tức) để ưu tiên fact cốt lõi.
  - Phép đo offline chỉ kiểm chứng cơ chế bộ nhớ xác định: `estimate_tokens` không phải hóa đơn API thật, `recall_points` so khớp chuỗi con chưa tự phát hiện mâu thuẫn ngữ nghĩa (nên cần test phủ định), và `heuristic_quality` không thay thế được đánh giá chất lượng ngôn ngữ của LLM thật.

### 2. Test cá nhân và bằng chứng kiểm chứng
- File `lab/tests/student/test_agents.py` gồm **4 test cốt lõi** (`test_user_markdown_read_write_edit`, `test_compact_trigger`, `test_cross_session_recall`, `test_compact_reduces_prompt_load_on_long_thread`) dùng `tmp_path` cô lập và **2 test ngoài dataset**:
  - `test_off_dataset_correction_and_noise_isolation`: kiểm tra tên, địa danh, nghề mới hoàn toàn ngoài dataset (`Trần Minh Huy`, `Cần Thơ -> Đà Lạt`, `data analyst -> data engineer`, nhiễu `Singapore` và `scrum master`) kèm assertion phủ định và tách biệt user `user_x` / `user_y`.
  - `test_path_traversal_rejected_and_unicode_nfd_recall`: kiểm tra chặn `../escape`, `..\\escape`, `C:/Windows/win.ini` và chuẩn hóa Unicode NFD trong `recall_points`.
- **Log chạy thật:**
  - `lab/results/pytest-core.txt`: `27 passed in 0.68s`
  - `lab/results/pytest-student.txt`: `6 passed in 0.38s`
  - Tổng bộ test (`python lab/tools/test_lab.py -q`): `53 passed in 3.73s`
  - Kiểm tra file khóa (`python lab/tools/check_frozen.py`): `FROZEN OK: 39/39 protected files match.`

### 3. Lỗi thực tế đã phát hiện, cách sửa và kiểm chứng lại
1. **Lỗi tách mệnh đề làm hỏng phủ định ở `conv-03`:** Ban đầu `_split_clauses` trong `lab/src/memory_store.py` tách chuỗi theo `\s+(?:chứ|nhưng|còn)\s+`, vô tình cắt đôi cụm `"không còn ở Đà Nẵng"` thành `"không"` và `"ở Đà Nẵng"`. Mệnh đề sau mất chữ `"không"` nên ghi đè ngược nơi ở từ `Huế` về lại `Đà Nẵng`, khiến Standard recall chỉ đạt `0.93`.
   - **Cách sửa:** Đổi regex tách từ `"còn"` thành `(?<!không)(?<!chưa)\s+còn\s+` để không cắt cụm phủ định.
   - **Kiểm chứng lại:** Standard recall tăng từ `0.93` lên `1.00`, toàn bộ `27/27` core tests pass.
2. **Lỗi bỏ sót mẫu nghề nghiệp ở test ngoài dataset (`test_cross_session_recall`):** Câu `"Hiện tại mình đang sống ở Cần Thơ và làm data engineer."` ban đầu không trích xuất được `data engineer` vì `_extract_profession` chưa có mẫu `và\s+làm`.
   - **Cách sửa:** Bổ sung `và\s+làm` vào nhóm pattern trong `_extract_profession`.
   - **Kiểm chứng lại:** `pytest-student.txt` chuyển từ `1 failed, 5 passed` lên `6 passed in 0.38s`.

---

## Bonus và tự đánh giá

- **Phần Bonus (B1–B3):** Không thực hiện (`0/10`), tập trung hoàn thiện đầy đủ 100 điểm bắt buộc chạy offline, sạch và tái hiện được.
- **Tự đánh giá phần bắt buộc (100/100):**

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
| C9 | Test cá nhân | 5/5 | 4 test cốt lõi + 2 test ngoài dataset trong `lab/tests/student/test_agents.py`, `6 passed` |
| C10 | Báo cáo và bằng chứng | 10/10 | Báo cáo đầy đủ + 3 file log thật trong `lab/results/` + `FROZEN OK` |
| | **Tổng bắt buộc** | **100/100** | **Bonus: 0/10** |

---

## AI, tài liệu tham khảo và khó khăn

- **Công cụ AI sử dụng:** Trợ lý AI (Antigravity / Gemini) hỗ trợ phân tích yêu cầu đề bài, rà soát cấu trúc regex tách mệnh đề tiếng Việt, viết bộ test cá nhân và kiểm tra lại độ phủ so với rubric. Mọi đoạn mã đều được tự kiểm tra bằng `pytest`, `check_frozen.py`, và chạy thực tế `benchmark.py` hai lần để xác minh kết quả.
- **Tài liệu tham khảo:** Các tài liệu chính thức trong repo đề (`docs/contracts.md`, `docs/CHECKPOINTS.md`, `docs/RUBRIC.md`, `docs/RULES.md`, `docs/student_guide.md`, `lab/src/vi_text.py`).
- **Khó khăn và quyết định thiết kế chính:**
  - Khó khăn lớn nhất là xử lý tiếng Việt có câu đính chính phức hợp (`"giờ ở Huế chứ không còn ở Đà Nẵng"`) và câu nhiễu mà không phụ thuộc từ khóa cứng của dataset. Quyết định lưu `User.md` dưới dạng key-value có cấu trúc theo `PROFILE_FIELDS` kết hợp tách mệnh đề theo ngữ cảnh phủ định giúp loại bỏ hoàn toàn tình trạng rò rỉ fact cũ vào câu trả lời.
  - Với `summarize_messages`, quyết định ưu tiên giữ các câu mang fact ổn định trước các câu bối cảnh dài giúp vượt qua bài kiểm tra nén lặp nhiều lần mà vẫn cắt giảm mạnh lượng token prompt ở thread dài.
