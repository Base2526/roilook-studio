# โมเดลและใบอนุญาต

- โค้ดแอปนี้ใช้ MediaPipe และ OpenCV ในการตรวจ landmark และย้ายภาพใบหน้า ไม่รวมไฟล์โมเดลใน repository
- MediaPipe Face Landmarker ดาวน์โหลดจาก URL ทางการของ Google เมื่อใช้งานครั้งแรกและตรวจ SHA-256 ใน `roilook/engine.py` โมเดลเก็บในพื้นที่ข้อมูลผู้ใช้
- [โค้ด MediaPipe](https://github.com/google-ai-edge/mediapipe) เป็น Apache-2.0 และ [model card ของ Face Mesh](https://storage.googleapis.com/mediapipe-assets/Model%20Card%20MediaPipe%20Face%20Mesh%20V2.pdf) ระบุ Apache-2.0 สำหรับโมเดลนั้น ขอบเขตใบอนุญาตของ `.task` bundle ที่ใช้จริงควรตรวจอีกครั้งก่อนแจกจ่ายตัวติดตั้งหรือใช้เชิงพาณิชย์
- ไม่ได้นำ InsightFace InSwapper หรือโมเดล FaceFusion ที่ระบุ Non-Commercial/ResearchRAIL มาใช้ในแอปนี้ [เอกสารใบอนุญาต FaceFusion](https://docs.facefusion.io/introduction/licenses) แยกใบอนุญาตซอร์สโค้ดกับโมเดลชัดเจน
- ภาพทดสอบใน `assets/demo` สร้างขึ้นสำหรับโปรเจกต์นี้ด้วยเครื่องมือ imagegen ใน Codex เมื่อ 4 ธันวาคม 2026 จาก prompt ให้สร้างภาพบุคคลสมมติหน้าตรง พื้นหลังสีเทา แสงสตูดิโอ ไม่มีข้อความหรือโลโก้

## ตัวเลือกสำหรับงานทั้งตัวแบบออฟไลน์

- ตัวตรวจท่าทางใช้ [MediaPipe Pose Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker) กับ [Pose Landmarker Lite model card](https://huggingface.co/litert-community/MediaPipe-PoseLandmarker-Lite) ซึ่งระบุ Apache-2.0 ไฟล์ `.task` ดาวน์โหลดครั้งแรกและตรวจ SHA-256 `59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a` ไม่รวมใน repository
- ตัวเลือกเอนจินภายนอกคือ [Wan2.2 Animate](https://github.com/Wan-Video/Wan2.2) โหมด replacement โค้ดและ [น้ำหนักหลัก](https://huggingface.co/Wan-AI/Wan2.2-Animate-14B) ระบุ Apache-2.0 แยกกัน ส่วน preprocessing ต้องใช้โมเดล detection, pose และ SAM2 เพิ่ม ตาม [คู่มือ preprocessing](https://github.com/Wan-Video/Wan2.2/blob/main/wan/modules/animate/preprocess/UserGuider.md) ต้องตรวจใบอนุญาตและแหล่งที่มาของน้ำหนักแต่ละชิ้นก่อนเช่า GPU หรือแจกจ่าย ไม่มีน้ำหนัก Wan รวมในโปรเจกต์นี้
- ภาพ `fullbody-reference-1.png`, `fullbody-reference-2.png` เป็นบุคคลสมมติที่สร้างด้วย imagegen ใน Codex จากคำสั่งภาษาอังกฤษให้เป็นภาพสตูดิโอเต็มตัว เห็นศีรษะ มือ เสื้อ และรองเท้าครบ คนแรกหญิงเอเชียตะวันออกเฉียงใต้ในแจ็กเก็ตสีน้ำเงิน คนที่สองชายเอเชียตะวันออกเฉียงใต้ในแจ็กเก็ตสีเบอร์กันดี พื้นหลังเรียบ ไม่มีแบรนด์ ข้อความ หรือคนจริง คลิป `fullbody-source.mp4` สร้างจากภาพแรกให้ขยับเล็กน้อยเพื่อทดสอบโค้ด ไม่พิสูจน์คุณภาพการเคลื่อนไหวจริง

- โปรเจกต์ยังไม่ได้เลือกใบอนุญาตแจกจ่ายซอร์สโค้ดของแอปเอง ต้องกำหนดก่อนเผยแพร่ต่อผู้อื่น

## ประเมินเอนจินที่คุณภาพสูงขึ้น (4 ธันวาคม 2026)

| ทางเลือก | โค้ด | น้ำหนักโมเดล | ผลบนเครื่องนี้ / คำตัดสิน |
| --- | --- | --- | --- |
| MediaPipe Face Landmarker + OpenCV ปัจจุบัน | [MediaPipe Apache-2.0](https://github.com/google-ai-edge/mediapipe/blob/master/LICENSE); OpenCV ตรวจแยก | `.task` ที่ดาวน์โหลดจาก Google ยังต้องยืนยันเงื่อนไข bundle ที่ใช้จริงก่อนแจกจ่าย | ทดสอบจริง CPU: 7.7 FPS และ worker latency 180 ms เฉลี่ยจากคลิปสังเคราะห์ 512×512 เมื่อสร้าง output สองสัดส่วน |
| InsightFace / InSwapper | [ซอร์ส MIT](https://github.com/deepinsight/insightface/blob/master/README.md) | [โมเดลที่เผยแพร่เป็น non-commercial research](https://github.com/deepinsight/insightface/blob/master/model_zoo/README.md); ชุด InSwapper ต้องขอสิทธิ์เพิ่มเติมจากเจ้าของ | ยังไม่โหลดหรือทดสอบความเร็ว/คุณภาพบนเครื่องนี้; ไม่รวมในตัวติดตั้งสำหรับผลิตภัณฑ์ขายสินค้า |
| เอนจิน generative อื่น | ต้องตรวจซอร์สเป็นรายโครงการ | ต้องตรวจน้ำหนักและสิทธิ์ใช้เชิงพาณิชย์แยกจากซอร์ส | NVIDIA GeForce 210 มี VRAM เพียง 1 GB จึงยังไม่เลือกสำหรับ live บนเครื่องนี้; ต้องมี GPU เป้าหมายและ benchmark จริงก่อนตัดสิน |

`FaceEngine` protocol และ `create_engine` factory คงไว้เพื่อเพิ่ม adapter ภายหลัง การประเมินคุณภาพใหม่ต้องใช้ชุดภาพหน้าตรง หันหน้า พูด ยิ้ม แสงต่างกัน และมือบัง พร้อมวัด FPS/latency และตรวจสิทธิ์น้ำหนักโมเดลก่อนรวมใน Setup การเปลี่ยนผม เสื้อ รูปร่าง และเสียงเป็นงานวิจัยแยกจาก MVP ใบหน้า
