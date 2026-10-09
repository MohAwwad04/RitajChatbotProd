// GENERATED FILE — do not edit by hand.
//
// Written by scripts/sync_extension_actions.py from data/navigation.yaml, and
// checked by scripts/check_extension.py, which fails the build if this file and
// the registry disagree.
//
// This is the extension's offline copy of the reviewed destinations. It is what
// makes the page-finder work when the backend is unreachable — asleep, mid
// redeploy, or deliberately `not-ready` because no corpus has been approved yet.
// When the network IS available the panel prefers /v2/navigation/actions, so a
// destination can be withdrawn server-side without waiting for a Store review.
//
// Only approved, enabled actions appear here. Every URL in this file is still
// validated by navigation.js before chrome.tabs.create() is called: a generated
// file is not a trusted file, and the point of the client-side check is that it
// does not trust its own inputs either.
//
// 32 approved destinations.

export const REGISTRY_VERSION = '623b42531ff6'

export const BUNDLED_ACTIONS = [
    {
      "id": "academic-applications",
      "label_ar": "فتح تغيير التخصص",
      "label_en": "Open Academic Applications - Specalization & Transfer",
      "url": "https://ritaj.birzeit.edu/acap/application",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Academic Applications - Specalization & Transfer",
        "تغيير التخصص",
        "طلب تحويل التخصص"
      ],
      "intents_en": [
        "open Academic Applications - Specalization & Transfer",
        "where do i find Academic Applications - Specalization & Transfer",
        "how do i view Academic Applications - Specalization & Transfer",
        "change major",
        "transfer specialization",
        "academic transfer"
      ],
      "path_ar": [
        "Site Map",
        "Academic",
        "Academic Applications - Specalization & Transfer"
      ],
      "path_en": [
        "Site Map",
        "Academic",
        "Academic Applications - Specalization & Transfer"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "academic-calendar",
      "label_ar": "فتح التقويم الأكاديمي",
      "label_en": "Open the academic calendar",
      "url": "https://ritaj.birzeit.edu/academic-calendar",
      "auth_required": false,
      "requires_confirmation": true,
      "intents_ar": [
        "اين اجد التقويم الاكاديمي",
        "وين التقويم الاكاديمي",
        "افتح التقويم الاكاديمي",
        "صفحه التقويم الاكاديمي",
        "اعرض التقويم",
        "متى يبدأ الفصل",
        "موعد بداية الفصل"
      ],
      "intents_en": [
        "where is the academic calendar",
        "where can i find the academic calendar",
        "open the academic calendar",
        "show me the academic calendar",
        "go to the calendar page",
        "when does the semester start",
        "semester start date"
      ],
      "path_ar": [
        "Home",
        "Academic Calendar"
      ],
      "path_en": [
        "Home",
        "Academic Calendar"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "academic-messages",
      "label_ar": "فتح الرسائل الاكاديمية",
      "label_en": "Open Academic Messages",
      "url": "https://ritaj.birzeit.edu/student/academic-msgs/",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Academic Messages",
        "الرسائل الاكاديمية",
        "رسائل المرشد"
      ],
      "intents_en": [
        "open Academic Messages",
        "where do i find Academic Messages",
        "how do i view Academic Messages",
        "my academic messages",
        "advisor messages"
      ],
      "path_ar": [
        "Site Map",
        "Student Menu",
        "Academic Messages"
      ],
      "path_en": [
        "Site Map",
        "Student Menu",
        "Academic Messages"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "academic-record",
      "label_ar": "فتح السجل الاكاديمي",
      "label_en": "Open Academic Record",
      "url": "https://ritaj.birzeit.edu/student/marks/term-summary",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Academic Record",
        "السجل الاكاديمي",
        "معدلي",
        "كشف علاماتي"
      ],
      "intents_en": [
        "open Academic Record",
        "where do i find Academic Record",
        "how do i view Academic Record",
        "my transcript",
        "my gpa",
        "where is my academic record"
      ],
      "path_ar": [
        "Site Map",
        "Student Menu",
        "Academic Record"
      ],
      "path_en": [
        "Site Map",
        "Student Menu",
        "Academic Record"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "advisory-plan",
      "label_ar": "فتح الخطة الاسترشادية",
      "label_en": "Open Advisory Plan Sheet",
      "url": "https://ritaj.birzeit.edu/student/plan/advisory-sheet/",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Advisory Plan Sheet",
        "الخطة الاسترشادية",
        "خطة الارشاد"
      ],
      "intents_en": [
        "open Advisory Plan Sheet",
        "where do i find Advisory Plan Sheet",
        "how do i view Advisory Plan Sheet",
        "my advisory plan",
        "advisor plan sheet"
      ],
      "path_ar": [
        "Site Map",
        "Student Menu",
        "Advisory Plan Sheet"
      ],
      "path_en": [
        "Site Map",
        "Student Menu",
        "Advisory Plan Sheet"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "change-password",
      "label_ar": "فتح تغيير كلمة المرور",
      "label_en": "Open Change Password",
      "url": "https://ritaj.birzeit.edu/hemis/common/password-update",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Change Password",
        "تغيير كلمة المرور",
        "تحديث كلمة السر"
      ],
      "intents_en": [
        "open Change Password",
        "where do i find Change Password",
        "how do i view Change Password",
        "change my password",
        "update my password"
      ],
      "path_ar": [
        "Site Map",
        "Settings",
        "Change Password"
      ],
      "path_en": [
        "Site Map",
        "Settings",
        "Change Password"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "community-work",
      "label_ar": "فتح تسجيل العمل التعاوني",
      "label_en": "Open Registration of Community Work",
      "url": "https://ritaj.birzeit.edu/hemis/community-work/work-apply-form",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Registration of Community Work",
        "تسجيل العمل التعاوني",
        "ساعات العمل التعاوني"
      ],
      "intents_en": [
        "open Registration of Community Work",
        "where do i find Registration of Community Work",
        "how do i view Registration of Community Work",
        "register community work",
        "community service hours"
      ],
      "path_ar": [
        "Site Map",
        "Student Menu",
        "Registration of Community Work"
      ],
      "path_en": [
        "Site Map",
        "Student Menu",
        "Registration of Community Work"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "complaints",
      "label_ar": "فتح الشكاوى والاقتراحات",
      "label_en": "Open Complaints and Suggestions",
      "url": "https://ritaj.birzeit.edu/suggestions/",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Complaints and Suggestions",
        "الشكاوى والاقتراحات",
        "تقديم شكوى"
      ],
      "intents_en": [
        "open Complaints and Suggestions",
        "where do i find Complaints and Suggestions",
        "how do i view Complaints and Suggestions",
        "send a complaint",
        "make a suggestion"
      ],
      "path_ar": [
        "Site Map",
        "Administration",
        "Complaints and Suggestions"
      ],
      "path_en": [
        "Site Map",
        "Administration",
        "Complaints and Suggestions"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "contact-information",
      "label_ar": "فتح معلومات الاتصال",
      "label_en": "Open My Contact Information",
      "url": "https://ritaj.birzeit.edu/person-maintained/contact-info",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح My Contact Information",
        "معلومات الاتصال",
        "تحديث بياناتي"
      ],
      "intents_en": [
        "open My Contact Information",
        "where do i find My Contact Information",
        "how do i view My Contact Information",
        "update my contact details",
        "change my phone number"
      ],
      "path_ar": [
        "Site Map",
        "Personal Profile",
        "My Contact Information"
      ],
      "path_en": [
        "Site Map",
        "Personal Profile",
        "My Contact Information"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "course-browser",
      "label_ar": "تصفح المساقات",
      "label_en": "Browse courses",
      "url": "https://ritaj.birzeit.edu/hemis/bu/hierarchy?mode=CB",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "تصفح المساقات",
        "افتح قائمه المساقات",
        "ابحث عن مساق"
      ],
      "intents_en": [
        "browse courses",
        "open the course browser",
        "show me the course list",
        "find a course"
      ],
      "path_ar": [
        "Academic",
        "Course Browser"
      ],
      "path_en": [
        "Academic",
        "Course Browser"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "course-registration",
      "label_ar": "فتح تسجيل المساقات",
      "label_en": "Open course registration",
      "url": "https://ritaj.birzeit.edu/reg/",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "كيف اسجل المساقات",
        "كيف اسجل المواد",
        "وين اسجل المساقات",
        "افتح تسجيل المساقات",
        "صفحه التسجيل",
        "اذهب الى التسجيل",
        "وين اسجل المساقات",
        "بدي انزل مساقات"
      ],
      "intents_en": [
        "how do i register for courses",
        "how can i register for courses",
        "where can i register for courses",
        "open course registration",
        "go to registration",
        "open the registration page",
        "where do i register for courses",
        "take me to course registration"
      ],
      "path_ar": [
        "Home",
        "Registration for First Semester 2026/2027"
      ],
      "path_en": [
        "Home",
        "Registration for First Semester 2026/2027"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "course-schedule",
      "label_ar": "فتح جدولي",
      "label_en": "Open Course Schedule",
      "url": "https://ritaj.birzeit.edu/student/schedule",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Course Schedule",
        "جدولي",
        "الجدول الدراسي",
        "وين جدولي",
        "كيف اشوف جدولي"
      ],
      "intents_en": [
        "open Course Schedule",
        "where do i find Course Schedule",
        "how do i view Course Schedule",
        "where is my schedule",
        "where do i find my schedule",
        "how do i see my schedule",
        "my timetable",
        "show me my schedule"
      ],
      "path_ar": [
        "Site Map",
        "Academic",
        "Course Schedule"
      ],
      "path_en": [
        "Site Map",
        "Academic",
        "Course Schedule"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "final-exam-schedule",
      "label_ar": "فتح جدول امتحاناتي النهائية",
      "label_en": "Open My Final Exam Schedule",
      "url": "https://ritaj.birzeit.edu/student/final-schedule",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح My Final Exam Schedule",
        "جدول امتحاناتي النهائية",
        "برنامج الامتحانات النهائية"
      ],
      "intents_en": [
        "open My Final Exam Schedule",
        "where do i find My Final Exam Schedule",
        "how do i view My Final Exam Schedule",
        "my final exams",
        "when are my final exams"
      ],
      "path_ar": [
        "Site Map",
        "Academic",
        "My Final Exam Schedule"
      ],
      "path_en": [
        "Site Map",
        "Academic",
        "My Final Exam Schedule"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "final-exams-all",
      "label_ar": "فتح برنامج الامتحانات النهائية العام",
      "label_en": "Open Final Exams Schedule",
      "url": "https://ritaj.birzeit.edu/hemis-admin/final-exam/all-exams",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Final Exams Schedule",
        "برنامج الامتحانات النهائية العام"
      ],
      "intents_en": [
        "open Final Exams Schedule",
        "where do i find Final Exams Schedule",
        "how do i view Final Exams Schedule",
        "all final exams schedule",
        "university final exams"
      ],
      "path_ar": [
        "Site Map",
        "Academic",
        "Final Exams Schedule"
      ],
      "path_en": [
        "Site Map",
        "Academic",
        "Final Exams Schedule"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "financial-record",
      "label_ar": "فتح رصيدي",
      "label_en": "Open Financial Record",
      "url": "https://ritaj.birzeit.edu/student/fin-balance",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Financial Record",
        "رصيدي",
        "الوضع المالي",
        "السجل المالي",
        "رسومي"
      ],
      "intents_en": [
        "open Financial Record",
        "where do i find Financial Record",
        "how do i view Financial Record",
        "my balance",
        "my tuition balance",
        "where are my fees"
      ],
      "path_ar": [
        "Site Map",
        "Student Menu",
        "Financial Record"
      ],
      "path_en": [
        "Site Map",
        "Student Menu",
        "Financial Record"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "library-books",
      "label_ar": "فتح الكتب المستعارة",
      "label_en": "Open Library Books",
      "url": "https://ritaj.birzeit.edu/library/user-docs-status",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Library Books",
        "الكتب المستعارة",
        "استعارة الكتب"
      ],
      "intents_en": [
        "open Library Books",
        "where do i find Library Books",
        "how do i view Library Books",
        "my borrowed books",
        "library loans"
      ],
      "path_ar": [
        "Site Map",
        "Personal Profile",
        "Library Books"
      ],
      "path_en": [
        "Site Map",
        "Personal Profile",
        "Library Books"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "message-boards",
      "label_ar": "فتح لوحات الإعلانات",
      "label_en": "Open the message boards",
      "url": "https://ritaj.birzeit.edu/bzu-msgs/boards",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح لوحات الاعلانات",
        "اعرض الاعلانات",
        "افتح اللوحات"
      ],
      "intents_en": [
        "open the message boards",
        "show announcements",
        "open the boards"
      ],
      "path_ar": [
        "Home",
        "General Information & Links",
        "University Boards"
      ],
      "path_en": [
        "Home",
        "General Information & Links",
        "University Boards"
      ],
      "min_confidence": 0.8
    },
    {
      "id": "midterm-exams",
      "label_ar": "فتح جدول امتحانات الساعة",
      "label_en": "Open Midterm Exams Schedule",
      "url": "https://ritaj.birzeit.edu/be1/academic/exam-reservations/all-hour-exams",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Midterm Exams Schedule",
        "جدول امتحانات الساعة",
        "امتحانات نصفي"
      ],
      "intents_en": [
        "open Midterm Exams Schedule",
        "where do i find Midterm Exams Schedule",
        "how do i view Midterm Exams Schedule",
        "midterm exam schedule",
        "hour exams schedule"
      ],
      "path_ar": [
        "Site Map",
        "Academic",
        "Midterm Exams Schedule"
      ],
      "path_en": [
        "Site Map",
        "Academic",
        "Midterm Exams Schedule"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "minor-claim",
      "label_ar": "فتح طلب تخصص فرعي",
      "label_en": "Open Claiming Minor",
      "url": "https://ritaj.birzeit.edu/student/forms/minor-diploma/minor/",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Claiming Minor",
        "طلب تخصص فرعي",
        "تقديم طلب تخصص فرعي"
      ],
      "intents_en": [
        "open Claiming Minor",
        "where do i find Claiming Minor",
        "how do i view Claiming Minor",
        "apply for a minor",
        "declare a minor"
      ],
      "path_ar": [
        "Site Map",
        "Academic",
        "Claiming Minor"
      ],
      "path_en": [
        "Site Map",
        "Academic",
        "Claiming Minor"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "official-documents",
      "label_ar": "فتح طلب وثيقة رسمية",
      "label_en": "Open Official Documents Request",
      "url": "https://ritaj.birzeit.edu/be1/en/student/registration-e-documents/list-rfc-requests",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Official Documents Request",
        "طلب وثيقة رسمية",
        "طلب شهادة تخرج"
      ],
      "intents_en": [
        "open Official Documents Request",
        "where do i find Official Documents Request",
        "how do i view Official Documents Request",
        "request transcript",
        "request official document",
        "graduation certificate"
      ],
      "path_ar": [
        "Site Map",
        "Student Menu",
        "Official Documents Request"
      ],
      "path_en": [
        "Site Map",
        "Student Menu",
        "Official Documents Request"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "phone-directory",
      "label_ar": "فتح دليل الهاتف",
      "label_en": "Open Phone Directory",
      "url": "https://ritaj.birzeit.edu/emergancy-phones",
      "auth_required": false,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Phone Directory",
        "دليل الهاتف",
        "ارقام الطوارئ"
      ],
      "intents_en": [
        "open Phone Directory",
        "where do i find Phone Directory",
        "how do i view Phone Directory",
        "university phone directory",
        "emergency phone numbers"
      ],
      "path_ar": [
        "Phone Directory"
      ],
      "path_en": [
        "Phone Directory"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "published-grades",
      "label_ar": "فتح علاماتي",
      "label_en": "Open Published Grades (1'st, HW, ..)",
      "url": "https://ritaj.birzeit.edu/student/marks/grades-sheet",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Published Grades (1'st, HW, ..)",
        "علاماتي",
        "كشف العلامات",
        "وين علاماتي",
        "كيف اشوف علاماتي"
      ],
      "intents_en": [
        "open Published Grades (1'st, HW, ..)",
        "where do i find Published Grades (1'st, HW, ..)",
        "how do i view Published Grades (1'st, HW, ..)",
        "where are my grades",
        "how do i see my grades",
        "my grades",
        "course marks"
      ],
      "path_ar": [
        "Site Map",
        "Student Menu",
        "Published Grades (1'st, HW, ..)"
      ],
      "path_en": [
        "Site Map",
        "Student Menu",
        "Published Grades (1'st, HW, ..)"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "recommendation-requests",
      "label_ar": "فتح طلب توصية",
      "label_en": "Open Recommendation Requests",
      "url": "https://ritaj.birzeit.edu/student/forms/recommendation",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Recommendation Requests",
        "طلب توصية",
        "وين الاقي طلب التوصية",
        "رسالة توصية"
      ],
      "intents_en": [
        "open Recommendation Requests",
        "where do i find Recommendation Requests",
        "how do i view Recommendation Requests",
        "request recommendation letter",
        "letter of recommendation"
      ],
      "path_ar": [
        "Site Map",
        "Management Tasks",
        "Recommendation Requests"
      ],
      "path_en": [
        "Site Map",
        "Management Tasks",
        "Recommendation Requests"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "registration-of-minor",
      "label_ar": "فتح طلب دبلوم التربية",
      "label_en": "Open Education Diploma Program Application",
      "url": "https://ritaj.birzeit.edu/student/forms/minor-diploma/",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Education Diploma Program Application",
        "طلب دبلوم التربية"
      ],
      "intents_en": [
        "open Education Diploma Program Application",
        "where do i find Education Diploma Program Application",
        "how do i view Education Diploma Program Application",
        "education diploma application"
      ],
      "path_ar": [
        "Site Map",
        "Academic",
        "Education Diploma Program Application"
      ],
      "path_en": [
        "Site Map",
        "Academic",
        "Education Diploma Program Application"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "ritaj-home",
      "label_ar": "فتح بوابة ريتاج",
      "label_en": "Open the Ritaj portal",
      "url": "https://ritaj.birzeit.edu/",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح ريتاج",
        "اذهب الى ريتاج",
        "افتح بوابه ريتاج"
      ],
      "intents_en": [
        "open ritaj",
        "go to ritaj",
        "open the ritaj portal"
      ],
      "path_ar": [
        "Home"
      ],
      "path_en": [
        "Home"
      ],
      "min_confidence": 0.9
    },
    {
      "id": "scholarship-application",
      "label_ar": "فتح طلب منحة",
      "label_en": "Open Scholarship Application",
      "url": "https://ritaj.birzeit.edu/be1/financial/student-aid/list-student-applications",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Scholarship Application",
        "طلب منحة",
        "كيف اقدم طلب منحة",
        "مساعدة مالية"
      ],
      "intents_en": [
        "open Scholarship Application",
        "where do i find Scholarship Application",
        "how do i view Scholarship Application",
        "apply for a scholarship",
        "student aid application"
      ],
      "path_ar": [
        "Site Map",
        "Student Menu",
        "Scholarship Application"
      ],
      "path_en": [
        "Site Map",
        "Student Menu",
        "Scholarship Application"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "siblings-scholarship",
      "label_ar": "فتح منحة الاخوة",
      "label_en": "Open Siblings Scholarship",
      "url": "https://ritaj.birzeit.edu/student/scholarships/list-brother-scholarship",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Siblings Scholarship",
        "منحة الاخوة",
        "منحة الأشقاء"
      ],
      "intents_en": [
        "open Siblings Scholarship",
        "where do i find Siblings Scholarship",
        "how do i view Siblings Scholarship",
        "sibling scholarship",
        "brother scholarship"
      ],
      "path_ar": [
        "Site Map",
        "Financial",
        "Siblings Scholarship"
      ],
      "path_en": [
        "Site Map",
        "Financial",
        "Siblings Scholarship"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "site-map",
      "label_ar": "فتح خريطة الموقع",
      "label_en": "Open Site Map",
      "url": "https://ritaj.birzeit.edu/site-map",
      "auth_required": false,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Site Map",
        "خريطة الموقع",
        "وين الاقي صفحة"
      ],
      "intents_en": [
        "open Site Map",
        "where do i find Site Map",
        "how do i view Site Map",
        "where can i find a page",
        "find a page on ritaj"
      ],
      "path_ar": [
        "Site Map"
      ],
      "path_en": [
        "Site Map"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "student-employment",
      "label_ar": "فتح عمل الطالب",
      "label_en": "Open Student Employment",
      "url": "https://ritaj.birzeit.edu/student/paid-work/student",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Student Employment",
        "عمل الطالب",
        "تشغيل الطلبة"
      ],
      "intents_en": [
        "open Student Employment",
        "where do i find Student Employment",
        "how do i view Student Employment",
        "student job",
        "work study"
      ],
      "path_ar": [
        "Site Map",
        "Student Menu",
        "Student Employment"
      ],
      "path_en": [
        "Site Map",
        "Student Menu",
        "Student Employment"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "student-plan",
      "label_ar": "فتح الخطة الدراسية",
      "label_en": "Open Student Plan",
      "url": "https://ritaj.birzeit.edu/student/plan/",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح Student Plan",
        "الخطة الدراسية",
        "خطة الطالب"
      ],
      "intents_en": [
        "open Student Plan",
        "where do i find Student Plan",
        "how do i view Student Plan",
        "my study plan",
        "degree plan"
      ],
      "path_ar": [
        "Site Map",
        "Student Menu",
        "Student Plan"
      ],
      "path_en": [
        "Site Map",
        "Student Menu",
        "Student Plan"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "user-settings",
      "label_ar": "فتح إعدادات حسابي",
      "label_en": "Open User Settings",
      "url": "https://ritaj.birzeit.edu/users/",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح User Settings",
        "إعدادات حسابي",
        "اعدادات المستخدم"
      ],
      "intents_en": [
        "open User Settings",
        "where do i find User Settings",
        "how do i view User Settings",
        "account settings",
        "my settings"
      ],
      "path_ar": [
        "Site Map",
        "Personal Profile",
        "User Settings"
      ],
      "path_en": [
        "Site Map",
        "Personal Profile",
        "User Settings"
      ],
      "min_confidence": 0.75
    },
    {
      "id": "withdraw-course",
      "label_ar": "فتح طلب انسحاب من مساق",
      "label_en": "Open W Request",
      "url": "https://ritaj.birzeit.edu/student/withdraw/",
      "auth_required": true,
      "requires_confirmation": true,
      "intents_ar": [
        "افتح W Request",
        "طلب انسحاب من مساق",
        "طلب w"
      ],
      "intents_en": [
        "open W Request",
        "where do i find W Request",
        "how do i view W Request",
        "withdraw from a course",
        "request a w",
        "course withdrawal"
      ],
      "path_ar": [
        "Site Map",
        "Academic",
        "W Request"
      ],
      "path_en": [
        "Site Map",
        "Academic",
        "W Request"
      ],
      "min_confidence": 0.75
    }
  ]
