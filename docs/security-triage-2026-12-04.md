# บันทึกตรวจสอบการแจ้งเตือน SentinelOne — 4 ธันวาคม 2026

**ยังไม่ยืนยันว่าเป็น false positive และยังไม่อนุมัติให้ยกเว้นการตรวจจับ** หยุดรัน EXE และ Setup เพิ่มจนกว่าจะตรวจรายละเอียดใน SentinelOne หรือได้รับความเห็นจากผู้ดูแลระบบ

## หลักฐานที่ตรวจได้ในเครื่อง

| เวลาในเครื่อง | SentinelOne event | ไฟล์ | Detection engine |
| --- | --- | --- | --- |
| 12:36:34 | 31 | `%LOCALAPPDATA%/Programs/RoiLook Studio/RoiLookStudio.exe` (0.4.0) | `windows.preExecutionSuspicious` |
| 12:48:47–48 | 31 | `build/RoiLookStudio/RoiLookStudio.exe` และ `dist/RoiLookStudio/RoiLookStudio.exe` (0.4.1) | `windows.preExecutionSuspicious` |
| 12:59:52 | 31 | `dist/installer/RoiLookStudio-Setup-0.4.1.exe` | `windows.preExecutionSuspicious` |

SHA-256: EXE 0.4.1 ใน `build`, `dist` และโฟลเดอร์ติดตั้งทดสอบตรงกันที่ `97A1115F1B60F654EED67E010A523D416A7A608F791C10DDF36E5DE7396BE520` ส่วน Setup 0.4.1 คือ `E53AF044CA381FA67D72A4A17BBC370B076196F695D83D76DE44F83ECF34040B` ไฟล์ทั้งสอง `Get-AuthenticodeSignature` รายงาน `NotSigned` แฮชตรงกันยืนยันเพียงว่าเป็นไบต์เดียวกัน ไม่ได้พิสูจน์ความปลอดภัย

การอ่านซอร์สเฉพาะจุดพบว่า `roilook.engine` ดาวน์โหลดโมเดล Face Landmarker จาก Google พร้อมตรวจ SHA-256, `roilook.obs` ติดต่อ OBS ที่ localhost, `roilook.channels` เรียก FFmpeg และจำกัดปลายทาง RTMP ทดสอบเป็น loopback ยังไม่พบโค้ดส่งสื่อหรือรหัสผ่านไปปลายทางอื่นจากจุดที่ตรวจ แต่การตรวจนี้ไม่ครอบคลุมไบนารีทั้งหมดหรือ dependency ทุกตัว และไม่ใช่การวิเคราะห์มัลแวร์เต็มรูปแบบ

## ข้อมูลที่ต้องตรวจเพิ่ม

- รายละเอียด threat/behavior, พาธเต็ม, SHA-256, mitigation action และ event timeline จาก SentinelOne console
- ให้ผู้ดูแล SentinelOne ตรวจ incident และส่งตัวอย่าง/แฮชผ่านช่องทาง false-positive review ของผู้ผลิต หากเห็นว่าเหมาะสม
- ก่อนแจกจ่ายจริง ต้องกำหนดกระบวนการสร้างแพ็กเกจที่ตรวจสอบย้อนกลับได้ ตรวจ dependency และลงลายเซ็นโค้ดด้วยใบรับรองที่เชื่อถือได้ การลงลายเซ็นเพียงอย่างเดียวไม่พิสูจน์ว่าโค้ดปลอดภัย

ไม่ควรปิด SentinelOne, กู้คืนไฟล์ที่ถูกกักกัน, หรือเพิ่ม exclusion ก่อนทราบเหตุผลการตรวจจับ
