from __future__ import annotations

from typing import Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

_USER_LANGUAGES: dict[int, str] = {}

# Phrase-level translations preserve dynamic amounts, names, dates, and project codes.
_AMHARIC = {
    "Hi, ": "ሰላም፣ ",
    "🪙 System coin balance:": "🪙 የስርዓት ሳንቲም ቀሪ ሂሳብ፦",
    "👥 Referrals:": "👥 ሪፈራሎች፦",
    "Choose an option below.": "ከታች አንዱን ይምረጡ።",
    "Welcome. This bot shares academic learning tips and information about available support. Use /help to see what is available.": "እንኳን ደህና መጡ። ይህ ቦት የትምህርት ምክሮችንና ስለሚገኝ ድጋፍ መረጃ ያጋራል። የሚገኙ አገልግሎቶችን ለማየት /help ይጠቀሙ።",
    "Your referral was recorded. Rewards depend on the campaign's qualifying conditions and a verified eligible purchase.": "ሪፈራልዎ ተመዝግቧል። ሽልማቶች በዘመቻው ብቁነት መስፈርቶችና በተረጋገጠ ብቁ ግዢ ላይ ይመሰረታሉ።",
    "A new bot start was recorded through your referral link. A reward is considered only after a verified qualifying payment.": "አዲስ ተጠቃሚ በሪፈራል ሊንክዎ ቦቱን ከፍቷል። ሽልማት የሚታሰበው ብቁ ክፍያ ከተረጋገጠ በኋላ ብቻ ነው።",
    "<b>🆘 Help &amp; Support</b>\nChoose Message Support to send a question to the support team. For referral balances and campaign terms, open Referrals.": "<b>🆘 እገዛ እና ድጋፍ</b>\nጥያቄ ለድጋፍ ቡድኑ ለመላክ ለድጋፍ መልዕክት ይምረጡ። የሪፈራል ቀሪ ሂሳብና የዘመቻ ደንቦችን ለማየት ሪፈራሎችን ይክፈቱ።",
    "<b>🎓 Student Help Center</b>\n<i>Your study workspace and support, all in one place.</i>\n\n📚 <b>Projects</b>\nStart a project, share your instructions and files, and follow its progress.\n\n💼 <b>Wallet &amp; referrals</b>\nManage system coins, top-ups, your referral link, and rewards.\n\n📁 <b>Your files</b>\nOpen your projects and review the materials you sent.\n\n💬 <b>Need help?</b>\nSend a private question to the support team using the button below.": "<b>🎓 የተማሪ እገዛ ማዕከል</b>\n<i>የትምህርት ስራዎንና ድጋፍን በአንድ ቦታ ያግኙ።</i>\n\n📚 <b>ፕሮጀክቶች</b>\nፕሮጀክት ይጀምሩ፣ መመሪያዎንና ፋይሎችዎን ያጋሩ፣ እንዲሁም ሂደቱን ይከታተሉ።\n\n💼 <b>ዋሌት እና ሪፈራሎች</b>\nየስርዓት ሳንቲሞችን፣ ተጨማሪ ክፍያዎችን፣ የሪፈራል ሊንክዎንና ሽልማቶችን ያስተዳድሩ።\n\n📁 <b>ፋይሎችዎ</b>\nፕሮጀክቶችዎን ይክፈቱና የላኳቸውን ቁሳቁሶች ይመልከቱ።\n\n💬 <b>እገዛ ይፈልጋሉ?</b>\nከታች ያለውን ቁልፍ በመጠቀም ለድጋፍ ቡድኑ በግል ይጻፉ።",
    "Send your support question in one message (2–1,500 characters). It will be shared privately with the bot's configured administrators.": "የድጋፍ ጥያቄዎን በአንድ መልዕክት (2–1,500 ፊደላት) ይላኩ። ለቦቱ አስተዳዳሪዎች በግል ይደርሳል።",
    "Open the bot in a private chat to use your dashboard.": "ዳሽቦርድዎን ለመጠቀም ቦቱን በግል ውይይት ይክፈቱ።",
    "system coins": "የስርዓት ሳንቲሞች",
    "Referral Dashboard": "የሪፈራል ዳሽቦርድ",
    "Your service referral link is ready automatically. Share it any day; eligible verified service payments from each referred customer can earn commission for 365 days after their first valid referral.": "የሪፈራል ሊንክዎ በራስ-ሰር ተዘጋጅቷል። በማንኛውም ቀን ያጋሩት፤ ከሪፈራልዎ በኋላ ለ365 ቀናት በተገቢው የተረጋገጠ ክፍያ ላይ ኮሚሽን ሊያገኙ ይችላሉ።",
    "of each verified service payment for 1 year after referral": "በእያንዳንዱ የተረጋገጠ የአገልግሎት ክፍያ ላይ ከሪፈራሉ ጀምሮ ለ1 ዓመት",
    "Code:": "ኮድ፦",
    "Referred bot starts:": "በሊንኩ የገቡ፦",
    "Qualified customers:": "ብቁ ደንበኞች፦",
    "Pending:": "በመጠባበቅ ላይ፦",
    "Approved earned:": "የጸደቀ ገቢ፦",
    "Available:": "የሚገኝ፦",
    "Reserved:": "የተያዘ፦",
    "Paid:": "የተከፈለ፦",
    "Referral History": "የሪፈራል ታሪክ",
    "Reward History": "የሽልማት ታሪክ",
    "Request Withdrawal": "ገንዘብ ለማውጣት ይጠይቁ",
    "Referral Rules": "የሪፈራል ደንቦች",
    "Main Dashboard": "ዋና ዳሽቦርድ",
    "Share ": "ያጋሩ፦ ",
    "Wallet": "ዋሌት",
    "System Coin Wallet": "የስርዓት ሳንቲም ዋሌት",
    "💼 System Coin Wallet": "💼 የስርዓት ሳንቲም ዋሌት",
    "Balance:": "ቀሪ ሂሳብ፦",
    "Recent top-ups": "የቅርብ ጊዜ ተጨማሪ ክፍያዎች",
    "Recent wallet activity": "የቅርብ ጊዜ የዋሌት እንቅስቃሴ",
    "Top up your system coins": "የስርዓት ሳንቲሞችዎን ይጨምሩ",
    "Send the number of coins you want.": "መጨመር የሚፈልጉትን የሳንቲም ብዛት ይላኩ።",
    "Choose a package, pay, then upload a clear receipt image. Every top-up stays pending until an admin reviews the image and approves or rejects it.": "ፓኬጅ ይምረጡና ክፍያውን ይፈጽሙ፤ ከዚያ ግልጽ የደረሰኝ ምስል ይላኩ። አስተዳዳሪ ምስሉን እስኪመረምርና እስኪያጸድቅ ወይም እስኪከለክል ድረስ ጥያቄው በመጠባበቅ ላይ ይቆያል።",
    "Upload a clear image of the payment receipt. An admin will check the receiver, date, and amount before approving or rejecting the top-up.": "ግልጽ የክፍያ ደረሰኝ ምስል ይላኩ። አስተዳዳሪው ከማጽደቁ ወይም ከመከልከሉ በፊት ተቀባዩን፣ ቀኑንና መጠኑን ያረጋግጣል።",
    "Please upload a receipt image as a photo or image file. Text and transaction IDs are not accepted.": "እባክዎ ደረሰኙን እንደ ፎቶ ወይም የምስል ፋይል ይላኩ። ጽሑፍና የግብይት መለያዎች አይቀበሉም።",
    "This payment needs a receipt image. Text, SMS messages, and transaction IDs cannot be used; upload a photo or an image file.": "ለዚህ ክፍያ የደረሰኝ ምስል ያስፈልጋል። ጽሑፍ፣ SMS መልዕክትና የግብይት መለያ አይቀበሉም፤ ፎቶ ወይም የምስል ፋይል ይላኩ።",
    "This exact receipt image was already used for a payment. Upload a different receipt image.": "ይህ የደረሰኝ ምስል ለሌላ ክፍያ ተጠቅሟል። ሌላ ደረሰኝ ይላኩ።",
    "A receipt image for this project is already waiting for admin review.": "ለዚህ ፕሮጀክት የተላከ ደረሰኝ በአስተዳዳሪ ግምገማ ላይ ነው።",
    "Upload a clear image of your payment receipt for ": "ግልጽ የክፍያ ደረሰኝ ምስል ለዚህ ይላኩ፦ ",
    "The quotation is": "የዋጋ ጥቅሱ",
    "Payment receipt for project ": "የፕሮጀክት የክፍያ ደረሰኝ፦ ",
    " was approved. Your project can now be assigned to the team.": " ጸድቋል። ፕሮጀክትዎ አሁን ለቡድኑ ሊመደብ ይችላል።",
    " was rejected. Please upload a clear image of a valid receipt to submit it again.": " ተከልክሏል። እባክዎ እንደገና ግልጽና ትክክለኛ ደረሰኝ ይላኩ።",
    "An administrator will review the image and approve or reject it.": "አስተዳዳሪው ምስሉን መርምሮ ያጸድቃል ወይም ይከለክላል።",
    "Receipt image saved. An administrator will review it; no work starts until approval.": "የደረሰኙ ምስል ተቀምጧል። አስተዳዳሪ እስኪያጸድቀው ድረስ ሥራ አይጀምርም።",
    "This project is not waiting for a quotation payment.": "ይህ ፕሮጀክት የዋጋ ጥቅስ ክፍያን አይጠብቅም።",
    "This project is no longer waiting for a quotation payment.": "ይህ ፕሮጀክት ከአሁን በኋላ የዋጋ ጥቅስ ክፍያን አይጠብቅም።",
    "Payment receipt storage is not configured. Please contact support before retrying.": "የክፍያ ደረሰኝ ማስቀመጫ አልተዋቀረም። እንደገና ከመሞከርዎ በፊት ድጋፍን ያግኙ።",
    "The configured payment receipt destination is not a Telegram channel. Please contact support.": "የተዋቀረው የክፍያ ደረሰኝ መድረሻ የቴሌግራም ቻናል አይደለም። ድጋፍን ያግኙ።",
    "The configured payment receipt destination must be a private Telegram channel. Please contact support.": "የተዋቀረው የክፍያ ደረሰኝ መድረሻ የግል የቴሌግራም ቻናል መሆን አለበት። ድጋፍን ያግኙ።",
    "The configured project file destination must be a private Telegram channel. Please contact support.": "የተዋቀረው የፕሮጀክት ፋይል መድረሻ የግል የቴሌግራም ቻናል መሆን አለበት። ድጋፍን ያግኙ።",
    "Telegram could not store this receipt in the private payment channel. Please retry shortly.": "ቴሌግራም ይህን ደረሰኝ በግል የክፍያ ቻናል ማስቀመጥ አልቻለም። ቆይተው ይሞክሩ።",
    "The receipt image is over 10 MB. Upload a smaller image.": "የደረሰኙ ምስል ከ10 MB በላይ ነው። ከዚያ ያነሰ ምስል ይላኩ።",
    "The receipt image must be smaller than 10 MB. Upload a smaller image.": "የደረሰኙ ምስል ከ10 MB በታች መሆን አለበት። ከዚያ ያነሰ ምስል ይላኩ።",
    "Project receipt storage is not configured. Please contact support before retrying.": "የፕሮጀክት ደረሰኝ ማስቀመጫ አልተዋቀረም። እንደገና ከመሞከርዎ በፊት ድጋፍን ያግኙ።",
    "Telegram could not store this receipt in the project channel. Please retry shortly.": "ቴሌግራም ደረሰኙን በፕሮጀክት ቻናሉ ማስቀመጥ አልቻለም። ቆይተው እንደገና ይሞክሩ።",
    "I couldn't record the receipt. It has not been approved; please retry the upload.": "ደረሰኙን መመዝገብ አልቻልኩም፤ አልጸደቀም። እባክዎ እንደገና ይላኩ።",
    "A clear image of a valid receipt to submit it again.": "እንደገና ለማስገባት ትክክለኛና ግልጽ ደረሰኝ ይላኩ።",
    "📷 Upload payment receipt": "📷 የክፍያ ደረሰኝ ይላኩ",
    "🕓 Receipt pending admin review": "🕓 ደረሰኙ የአስተዳዳሪ ግምገማን ይጠብቃል",
    "📷 View Receipt": "📷 ደረሰኙን ይመልከቱ",
    "✅ Approve Receipt": "✅ ደረሰኙን ያጽድቁ",
    "❌ Reject Receipt": "❌ ደረሰኙን ይከልክሉ",
    "Upload Receipt": "ደረሰኝ ይላኩ",
    "Send a valid coin amount, such as 100 or 250.50.": "ትክክለኛ የሳንቲም መጠን ይላኩ፤ ለምሳሌ 100 ወይም 250.50።",
    "Choose where you paid:": "የከፈሉበትን አቅራቢ ይምረጡ፦",
    "Please upload a clear receipt image. Text messages, SMS files, and transaction IDs cannot be used for top-ups.": "እባክዎ ግልጽ የደረሰኝ ምስል ይላኩ። የጽሑፍ መልዕክቶች፣ የSMS ፋይሎችና የግብይት መለያዎች ለቶፕ አፕ አይቀበሉም።",
    "The receipt image is over 10 MB. Send a smaller image.": "የደረሰኙ ምስል ከ10 MB በላይ ነው። ከዚያ ያነሰ ምስል ይላኩ።",
    "The receipt image must be smaller than 10 MB. Send a smaller image.": "የደረሰኙ ምስል ከ10 MB በታች መሆን አለበት። ከዚያ ያነሰ ምስል ይላኩ።",
    "I couldn't read that image. Please upload the receipt image again.": "ያንን ምስል ማንበብ አልቻልኩም። እባክዎ ደረሰኙን እንደገና ይላኩ።",
    "Receipt image received for ": "የደረሰኝ ምስል ተቀብለናል፦ ",
    " coins. An admin will check the receiver, transfer amount, and payment date, then approve or reject it. No coins have been added yet.": " ሳንቲሞች። አስተዳዳሪው ተቀባዩን፣ የማስተላለፊያ መጠኑንና ቀኑን አረጋግጦ ያጸድቃል ወይም ይከለክላል። እስካሁን ሳንቲሞች አልተጨመሩም።",
    "This receipt has already been processed. Current status: ": "ይህ ደረሰኝ አስቀድሞ ተሰርቷል። አሁን ያለው ሁኔታ፦ ",
    "I couldn't save this receipt. Please try again from Wallet; your receipt has not been credited.": "ይህን ደረሰኝ ማስቀመጥ አልቻልኩም። ከዋሌት እንደገና ይሞክሩ፤ ሳንቲሞች አልተጨመሩም።",
    "This exact receipt image has already been submitted for a payment. Each receipt image can be used only once.": "ይህ የደረሰኝ ምስል ለክፍያ አስቀድሞ ተልኳል። እያንዳንዱ ምስል አንድ ጊዜ ብቻ ይጠቀማል።",
    "Review System Coin Top-Up": "የስርዓት ሳንቲም ቶፕ አፕ ግምገማ",
    "Image key:": "የምስሉ መለያ፦",
    "Package minimum:": "የፓኬጁ ዝቅተኛ መጠን፦",
    "Inspect the attached receipt image. Confirm recipient ": "የተያያዘውን የደረሰኝ ምስል ይመርምሩ። ተቀባዩ ",
    ", payment date within 72 hours, and transfer amount at least the package minimum.": "፣ የክፍያ ቀኑ በ72 ሰዓት ውስጥ መሆኑንና መጠኑ የፓኬጁን ዝቅተኛ ዋጋ ማሟላቱን ያረጋግጡ።",
    "New balance:": "አዲስ ቀሪ ሂሳብ፦",
    "Reason:": "ምክንያት፦",
    "Cancel": "ይተዉ",
    "Cancel top-up": "ተጨማሪ ክፍያውን ይተዉ",
    "Top Up Coins": "ሳንቲሞችን ይጨምሩ",
    "CBE": "ሲቢኢ",
    "Telebirr": "ቴሌብር",
    "Start Writing": "መጻፍ ይጀምሩ",
    "My Files": "ፋይሎቼ",
    "Referrals": "ሪፈራሎች",
    "Settings": "ቅንብሮች",
    "Help & Support": "እገዛ እና ድጋፍ",
    "Message Support": "ለድጋፍ መልዕክት ይላኩ",
    "Message preferences": "የመልዕክት ምርጫዎች",
    "Promotional messages": "የማስታወቂያ መልዕክቶች",
    "Feedback requests": "የአስተያየት ጥያቄዎች",
    "Transactional order updates remain available.": "ከትዕዛዝ ጋር የተያያዙ ማሳወቂያዎች እንደተለመደው ይደርሳሉ።",
    "Promotional messages are optional and off by default.": "የማስታወቂያ መልዕክቶች አማራጭ ናቸው፤ በነባሪ ጠፍተዋል።",
    "You can also stop feedback requests.": "የአስተያየት ጥያቄዎችንም ማቆም ይችላሉ።",
    "Language": "ቋንቋ",
    "Language:": "ቋንቋ፦",
    "Choose your language": "ቋንቋዎን ይምረጡ",
    "The selected language applies across user menus and messages.": "የመረጡት ቋንቋ በሁሉም የተጠቃሚ ምናሌዎችና መልዕክቶች ላይ ይተገበራል።",
    "Back to Settings": "ወደ ቅንብሮች ይመለሱ",
    "English": "እንግሊዝኛ",
    "Amharic": "አማርኛ",
    "Language updated to Amharic.": "ቋንቋው ወደ አማርኛ ተቀይሯል።",
    "Language updated to English.": "ቋንቋው ወደ እንግሊዝኛ ተቀይሯል።",
    "Preference saved.": "ምርጫው ተቀምጧል።",
    "On": "በርቷል",
    "Off": "ጠፍቷል",
    "Select a service": "አገልግሎት ይምረጡ",
    "Choose the type of academic project you want to create.": "ለመፍጠር የሚፈልጉትን የትምህርት ፕሮጀክት አይነት ይምረጡ።",
    "Assignment": "የቤት ስራ",
    "Research Proposal": "የምርምር ፕሮፖዛል",
    "Research Paper": "የምርምር ጽሑፍ",
    "Lab Report": "የላቦራቶሪ ሪፖርት",
    "Literature Review": "የጽሑፎች ግምገማ",
    "Thesis / Dissertation": "ተሲስ / የድግሪ ጽሑፍ",
    "Case Study": "የጉዳይ ጥናት",
    "Project Report": "የፕሮጀክት ሪፖርት",
    "Other": "ሌላ",
    "📝 Writing Services": "📝 የጽሑፍ አገልግሎቶች",
    "📋 My Academic Projects": "📋 የትምህርት ፕሮጀክቶቼ",
    "📁 My Academic Projects": "📁 የትምህርት ፕሮጀክቶቼ",
    "PROJECT DETAILS": "የፕሮጀክት ዝርዝሮች",
    "MATERIALS": "ቁሳቁሶች",
    "Type:": "አይነት፦",
    "Status:": "ሁኔታ፦",
    "Title:": "ርዕስ፦",
    "Customer instructions:": "የደንበኛ መመሪያዎች፦",
    "Supporting files:": "የድጋፍ ፋይሎች፦",
    "Research data:": "የምርምር ውሂብ፦",
    "Completion:": "አጠናቆት፦",
    "Progress:": "እድገት፦",
    "Quotation:": "የዋጋ ጥቅስ፦",
    "Payment receipt:": "የክፍያ ደረሰኝ፦",
    "Pending": "በመጠባበቅ ላይ",
    "Not Submitted": "አልተላከም",
    "Rejected": "ተከልክሏል",
    "Approved": "ጸድቋል",
    "Upload Instructions": "መመሪያዎችን ይጫኑ",
    "Upload Supporting Files": "የድጋፍ ፋይሎችን ይጫኑ",
    "Research Data": "የምርምር ውሂብ",
    "Review & Submit": "ይገምግሙ እና ያስገቡ",
    "Complete Required Fields": "አስፈላጊ መረጃዎችን ይሙሉ",
    "Cancel Project": "ፕሮጀክቱን ይሰርዙ",
    "Accept quotation": "የዋጋ ጥቅሱን ይቀበሉ",
    "Approve Receipt": "ደረሰኙን ያጽድቁ",
    "Reject Receipt": "ደረሰኙን ይከልክሉ",
    "Decline": "እምቢ ይበሉ",
    "Accept delivery": "ርክክቡን ያረጋግጡ",
    "Request revision": "ክለሳ ይጠይቁ",
    "You haven't created a project yet.": "እስካሁን ፕሮጀክት አልፈጠሩም።",
    "The automatic service referral campaign is not available right now.": "ራስ-ሰር የአገልግሎት ሪፈራል ዘመቻው አሁን አይገኝም።",
    "A referred customer paid for a service. You earned ": "በሪፈራልዎ የመጣ ደንበኛ ለአገልግሎት ከፍሏል። ያገኙት ",
    " is available in your referral dashboard.": " በሪፈራል ዳሽቦርድዎ ላይ ይገኛል።",
    "A referred customer paid for a service. Your ": "በሪፈራልዎ የመጣ ደንበኛ ለአገልግሎት ከፍሏል። ",
    " reward is awaiting administrator approval.": " ሽልማት የአስተዳዳሪ ማጽደቅን በመጠባበቅ ላይ ነው።",
    "Your referral reward was approved: ": "የሪፈራል ሽልማትዎ ጸድቋል፦ ",
    "Your referral withdrawal was approved. The manual payout is still pending.": "የሪፈራል ማውጣት ጥያቄዎ ጸድቋል። የእጅ ክፍያው ግን በመጠባበቅ ላይ ነው።",
    "Your order has been marked delivered.": "ትዕዛዝዎ እንደደረሰ ተመዝግቧል።",
    "How satisfied are you with the service you received?": "ባገኙት አገልግሎት ምን ያህል ረክተዋል?",
    "Have you received a grade or feedback from your instructor? Sharing a result is optional.": "ከአስተማሪዎ ውጤት ወይም አስተያየት አግኝተዋል? ውጤት ማጋራት አማራጭ ነው።",
    "Received and opens": "ደርሷል እና ይከፈታል",
    "I found a problem": "ችግር አግኝቻለሁ",
    "Very dissatisfied": "በጣም አልረካሁም",
    "Dissatisfied": "አልረካሁም",
    "Neutral": "መካከለኛ",
    "Satisfied": "ረክቻለሁ",
    "Very satisfied": "በጣም ረክቻለሁ",
    "Report a problem": "ችግር ሪፖርት ያድርጉ",
    "Skip": "ይዝለሉ",
    "I received my result": "ውጤቴን አግኝቻለሁ",
    "Not yet": "እስካሁን አላገኘሁም",
    "Prefer not to share": "ማጋራት አልመርጥም",
    "I need assistance": "እርዳታ እፈልጋለሁ",
    "Manage message preferences": "የመልዕክት ምርጫዎችን ያስተዳድሩ",
    "A Telegram bot start records an attributed user, not a sale or payable reward.": "የቴሌግራም ቦት መጀመር ሪፈራልን ይመዘግባል፤ ሽያጭ ወይም የሚከፈል ሽልማት አይደለም።",
    "Rewards require a genuine, server-verified qualifying payment.": "ሽልማት ለማግኘት እውነተኛ እና በሰርቨር የተረጋገጠ ብቁ ክፍያ ያስፈልጋል።",
    "Attribution follows the first valid referral and cannot be overwritten.": "የመጀመሪያው ትክክለኛ ሪፈራል ይቆያል፤ በኋላ በሌላ አይተካም።",
    "Project title": "የፕሮጀክት ርዕስ",
    "Project title saved.": "የፕሮጀክት ርዕሱ ተቀምጧል።",
    "Project instructions saved.": "የፕሮጀክቱ መመሪያዎች ተቀምጠዋል።",
    "Course / subject": "ኮርስ / ትምህርት ዘርፍ",
    "University": "ዩኒቨርሲቲ",
    "Department": "ክፍል",
    "Academic level": "የትምህርት ደረጃ",
    "📘 Diploma / Certificate": "📘 ዲፕሎማ / ሰርተፊኬት",
    "🎓 Bachelor's Degree": "🎓 የመጀመሪያ ዲግሪ",
    "🎓 Master's Degree": "🎓 የሁለተኛ ዲግሪ",
    "🎓 PhD / Doctorate": "🎓 የዶክትሬት ዲግሪ",
    "Other (send text)": "ሌላ (ጽሑፍ ይላኩ)",
    "🟨 Skipped: ": "🟨 የተዘለለ፦ ",
    "Skipped": "የተዘለለ",
    "Skip this field": "ይህን መስክ ይዝለሉ",
    "Skip this file": "ይህን ፋይል ይዝለሉ",
    "Skip deadline": "ቀኑን ይዝለሉ",
    "Choose academic level": "የትምህርት ደረጃ ይምረጡ",
    "Send the academic level you want us to use (up to 100 characters).": "እንድንጠቀምበት የሚፈልጉትን የትምህርት ደረጃ ይላኩ (እስከ 100 ፊደላት)።",
    "Academic level saved.": "የትምህርት ደረጃው ተቀምጧል።",
    "Deadline saved.": "የመጨረሻ ቀኑ ተቀምጧል።",
    "Project instructions": "የፕሮጀክቱ መመሪያዎች",
    "Pages / word count": "የገጽ / ቃላት ብዛት",
    "Referencing style": "የማጣቀሻ ዘይቤ",
    "Deadline": "የመጨረሻ ቀን",
    "REQUEST SUMMARY": "የጥያቄ ማጠቃለያ",
    "Instructions received": "መመሪያዎች ተቀብለናል",
    "Instructions uploaded as a file": "መመሪያዎች እንደ ፋይል ተጭነዋል",
    "Choose a deadline": "የመጨረሻ ቀን ይምረጡ",
    "📊 Detailed project progress update": "📊 ዝርዝር የፕሮጀክት እድገት ማሳወቂያ",
    "<b>Work completed</b>": "<b>የተጠናቀቀ ሥራ</b>",
    "The work has moved to quality review before delivery.": "ሥራው ከመድረሱ በፊት ለጥራት ግምገማ ተልኳል።",
    "Write a clear progress note for": "ግልጽ የእድገት ማስታወሻ ይጻፉ፦",
    " (10–2,000 characters). The customer will receive this note with the completion bar.": " (10–2,000 ፊደላት)። ደንበኛው ይህን ማስታወሻ ከአጠናቆት መለኪያው ጋር ያገኛል።",
    "Please send a detailed progress note in 10–2,000 characters.": "እባክዎ ዝርዝር የእድገት ማስታወሻን ከ10 እስከ 2,000 ፊደላት ይላኩ።",
    "Current:": "አሁን ያለው፦",
    "not selected": "አልተመረጠም",
    "January": "ጃንዋሪ",
    "February": "ፌብሩዋሪ",
    "March": "ማርች",
    "April": "ኤፕሪል",
    "May": "ሜይ",
    "June": "ጁን",
    "July": "ጁላይ",
    "August": "ኦገስት",
    "September": "ሴፕቴምበር",
    "October": "ኦክቶበር",
    "November": "ኖቬምበር",
    "December": "ዲሴምበር",
    "Mo": "ሰ",
    "Tu": "ማ",
    "We": "ረ",
    "Th": "ሐ",
    "Fr": "ዓ",
    "Sa": "ቅ",
    "Su": "እ",
    "Project file": "የፕሮጀክት ፋይል",
    "Not required for this project type": "ለዚህ የፕሮጀክት አይነት አያስፈልግም",
    "Proposal document": "የፕሮፖዛል ሰነድ",
    "Recorded research data": "የተመዘገበ የምርምር ውሂብ",
    "Recorded data": "የተመዘገበ ውሂብ",
    "Recorded data files:": "የተመዘገበ ውሂብ ፋይሎች፦",
    "Project files:": "የፕሮጀክት ፋይሎች፦",
    "What do you already have ready to send?": "ለመላክ ምን አዘጋጅተዋል?",
    "Use the buttons to add the details and files needed for this project type.": "ለዚህ የፕሮጀክት አይነት የሚያስፈልጉ ዝርዝሮችንና ፋይሎችን ለማከል ከታች ያሉትን ቁልፎች ይጠቀሙ።",
    "Still needed:": "አሁንም የሚያስፈልጉ፦",
    "Everything needed is ready. Send the project to the admin when you are ready.": "የሚያስፈልጉት ሁሉ ተዘጋጅተዋል። ሲዘጋጁ ፕሮጀክቱን ለአስተዳዳሪው ይላኩ።",
    "Add required items": "አስፈላጊ ነገሮችን ያክሉ",
    "Review & Send to Admin": "ይገምግሙ እና ለአስተዳዳሪ ይላኩ",
    "Choose the deadline using the calendar below.": "ከታች ያለውን ቀን መምረጫ በመጠቀም የመጨረሻ ቀን ይምረጡ።",
    "Choose today or a future deadline.": "ዛሬን ወይም ወደፊት ያለ ቀን ይምረጡ።",
    "Additional notes": "ተጨማሪ ማስታወሻዎች",
    "My Projects": "ፕሮጀክቶቼ",
    "No active projects are assigned to your Telegram account.": "ለቴሌግራም መለያዎ የተመደበ ንቁ ፕሮጀክት የለም።",
    "Project not found or you do not have access to it.": "ፕሮጀክቱ አልተገኘም ወይም የመዳረሻ ፈቃድ የለዎትም።",
    "Submitted": "ተልኳል",
    "Under review": "በግምገማ ላይ",
    "Quotation sent": "የዋጋ ጥቅስ ተልኳል",
    "Awaiting payment": "ክፍያ በመጠባበቅ ላይ",
    "Payment confirmed": "ክፍያ ተረጋግጧል",
    "Assigned to a writer": "ለጸሐፊ ተመድቧል",
    "In progress": "በሂደት ላይ",
    "Quality check": "የጥራት ምርመራ",
    "Ready for delivery": "ለማድረስ ዝግጁ ነው",
    "Delivered": "ደርሷል",
    "Completed": "ተጠናቋል",
    "Open referral dashboard": "የሪፈራል ዳሽቦርድን ይክፈቱ",
    "Use /start to open the bot": "/start በመጠቀም ቦቱን ይክፈቱ",
    "Please send a short description of the problem.": "እባክዎ የችግሩን አጭር መግለጫ ይላኩ።",
    "Thank you.": "እናመሰግናለን።",
    "No problem. Thank you.": "ምንም ችግር የለም። እናመሰግናለን።",
    "Cancelled.": "ተሰርዟል።",
    "Please keep the description between 2 and 2,000 characters.": "እባክዎ መግለጫውን ከ2 እስከ 2,000 ፊደላት ያድርጉ።",
    "Thanks for letting us know. An administrator will review the issue.": "ስላሳወቁን እናመሰግናለን። አስተዳዳሪ ጉዳዩን ይመረምራል።",
    "Please keep the result under 100 characters, or send /cancel.": "ውጤቱን ከ100 ፊደላት በታች ያድርጉ ወይም /cancel ይላኩ።",
    "Your voluntary result was saved with its grade format.": "የእርስዎ ውጤት ከውጤት አቀራረቡ ጋር ተቀምጧል።",
    "This request is no longer available.": "ይህ ጥያቄ ከእንግዲህ አይገኝም።",
    "Please keep the comment under 2,000 characters, or send /cancel.": "አስተያየቱን ከ2,000 ፊደላት በታች ያድርጉ ወይም /cancel ይላኩ።",
    "Your optional instructor comment was saved.": "አማራጭ የአስተማሪ አስተያየትዎ ተቀምጧል።",
    "Please keep feedback between 2 and 2,000 characters, or send /cancel.": "አስተያየቱን ከ2 እስከ 2,000 ፊደላት ያድርጉ ወይም /cancel ይላኩ።",
    "Thank you. Your optional feedback was saved.": "እናመሰግናለን። አማራጭ አስተያየትዎ ተቀምጧል።",
    "Use /start to open the bot, ": "/start በመጠቀም ቦቱን ይክፈቱ፣ ",
    "For privacy, manage message preferences in a private chat with this bot.": "ለግላዊነት ሲባል የመልዕክት ምርጫዎችን ከቦቱ ጋር በግል ውይይት ያስተዳድሩ።",
    "For privacy, open the bot in a private chat with this bot.": "ለግላዊነት ሲባል ቦቱን በግል ውይይት ይክፈቱ።",
    "Open a private chat with this bot to view or manage your referral information.": "የሪፈራል መረጃዎን ለማየት ወይም ለማስተዳደር ከቦቱ ጋር የግል ውይይት ይክፈቱ።",
    "For privacy, open your projects in a private chat with this bot.": "ለግላዊነት ሲባል ፕሮጀክቶችዎን ከቦቱ ጋር በግል ውይይት ይክፈቱ።",
    "Send one document or photo, or cancel from the project menu.": "አንድ ሰነድ ወይም ፎቶ ይላኩ፣ ወይም ከፕሮጀክት ምናሌው ይሰርዙ።",
    "Send one document or photo, or choose an option below.": "አንድ ሰነድ ወይም ፎቶ ይላኩ፣ ወይም ከታች ያለውን አማራጭ ይምረጡ።",
    "This file is over 20 MB. Send a smaller copy, or choose an option below.": "ይህ ፋይል ከ20 MB በላይ ነው። ትንሽ ቅጂ ይላኩ ወይም ከታች ያለውን አማራጭ ይምረጡ።",
    "✅ File received: ": "✅ ፋይሉ ተቀብለናል፦ ",
    "This file is over 20 MB. Send a smaller copy.": "ይህ ፋይል ከ20 MB በላይ ነው። ትንሽ ቅጂ ይላኩ።",
    "This project upload is no longer authorized. Reopen the project to continue.": "ይህን ፋይል ወደ ፕሮጀክቱ መጫን ከእንግዲህ አይፈቀድም። ለመቀጠል ፕሮጀክቱን እንደገና ይክፈቱ።",
    "The project file could not be recorded. Please retry the upload.": "የፕሮጀክቱን ፋይል መመዝገብ አልተቻለም። እባክዎ እንደገና ይጫኑት።",
    "Please send one message between 2 and 1,500 characters, or cancel from the menu.": "እባክዎ ከ2 እስከ 1,500 ፊደላት ያሉትን አንድ መልዕክት ይላኩ፣ ወይም ከምናሌው ይሰርዙ።",
    "Your writing request was sent to the team. They will follow up in this chat.": "የጽሑፍ ጥያቄዎ ለቡድኑ ተልኳል። በዚህ ውይይት ያገኙዎታል።",
    "Your support question was sent to the team. They will follow up in this chat.": "የድጋፍ ጥያቄዎ ለቡድኑ ተልኳል። በዚህ ውይይት ያገኙዎታል።",
    "The team could not be reached right now. Please try again later from Help & Support.": "ቡድኑን አሁን ማግኘት አልተቻለም። ከእገዛ እና ድጋፍ በኋላ እንደገና ይሞክሩ።",
    "Send a positive decimal amount, for example 250.00.": "እባክዎ ከዜሮ በላይ የሆነ መጠን ይላኩ፤ ለምሳሌ 250.00።",
    "Send `payment method | account or phone details`. Do not send a PIN, password, or authorization code. Details are encrypted before they are saved.": "`የክፍያ ዘዴ | የመለያ ወይም የስልክ ዝርዝር` ይላኩ። PIN፣ የይለፍ ቃል ወይም የማረጋገጫ ኮድ አይላኩ። ዝርዝሮቹ ከመቀመጣቸው በፊት ይመሰጠራሉ።",
    "For privacy, submit payout details in a private chat with this bot.": "ለግላዊነት ሲባል የክፍያ ዝርዝሮችን ከቦቱ ጋር በግል ውይይት ይላኩ።",
    "Use `payment method | account or phone details`.": "`የክፍያ ዘዴ | የመለያ ወይም የስልክ ዝርዝር` ይጠቀሙ።",
    "Confirm request": "ጥያቄውን ያረጋግጡ",
    "This draft is no longer editable.": "ይህን ረቂቅ ከእንግዲህ ማስተካከል አይቻልም።",
    "Send a value, or use Skip this field in the project menu.": "መረጃውን ይላኩ፣ ወይም በፕሮጀክት ምናሌው ውስጥ ይህን መስክ ይዝለሉ።",
    "Use the date format YYYY-MM-DD, for example 2026-12-15.": "YYYY-MM-DD የቀን ቅርጸትን ይጠቀሙ፤ ለምሳሌ 2026-12-15።",
    "Enter a positive quotation amount with at most two decimal places, such as 1250 or 1250.50.": "ከዜሮ በላይ የሆነ እና ከሁለት የዴሲማል አሃዞች ያልበለጠ የዋጋ መጠን ያስገቡ፤ ለምሳሌ 1250 ወይም 1250.50።",
    "This project is no longer eligible for a quotation.": "ይህ ፕሮጀክት ከእንግዲህ የዋጋ ጥቅስ ለመስጠት ብቁ አይደለም።",
    "Send a valid numeric Telegram user ID.": "ትክክለኛ የቁጥር ቴሌግራም የተጠቃሚ መለያ ይላኩ።",
    "Confirm payment before assigning the project.": "ፕሮጀክቱን ከመመደብዎ በፊት ክፍያውን ያረጋግጡ።",
    "Please describe the requested changes in 2–2,000 characters.": "እባክዎ የተጠየቁትን ለውጦች ከ2 እስከ 2,000 ፊደላት ባሉት ይግለጹ።",
    "That value could not be saved. Please check it and try again.": "ያ መረጃ ሊቀመጥ አልቻለም። እባክዎ ያረጋግጡትና እንደገና ይሞክሩ።",
    "I couldn't save that change. Try again, or return to My Projects.": "ያንን ለውጥ ማስቀመጥ አልቻልኩም። እንደገና ይሞክሩ ወይም ወደ ፕሮጀክቶቼ ይመለሱ።",
}


def set_cached_language(telegram_user_id: int, language_code: str) -> None:
    _USER_LANGUAGES[telegram_user_id] = "am" if language_code == "am" else "en"


def get_cached_language(telegram_user_id: int | None) -> str:
    if telegram_user_id is None:
        return "en"
    return _USER_LANGUAGES.get(telegram_user_id, "en")


def translate(text: str, telegram_user_id: int | None) -> str:
    if get_cached_language(telegram_user_id) != "am":
        return text
    if text.startswith("Please keep this field under ") and text.endswith(" characters."):
        limit = text[len("Please keep this field under "):-len(" characters.")]
        return f"እባክዎ በዚህ መስክ ከ{limit} ፊደላት ያነሰ ያስገቡ።"
    if text.startswith("Saved ") and " to " in text:
        filename, category = text[6:].rsplit(" to ", 1)
        return f"ተቀምጧል፦ {filename} ወደ {category}"
    if text.startswith("File received: ") and ". It has been linked to project " in text:
        filename, project_code = text[15:].split(". It has been linked to project ", 1)
        return f"ፋይሉ ተቀብለናል፦ {filename}። ከፕሮጀክት {project_code} ጋር ተያይዟል።"
    if text.startswith("Enter an amount from ") and " to " in text:
        limits, currency = text[21:].rsplit(" ", 1)
        minimum, maximum = limits.split(" to ", 1)
        return f"መጠኑን {minimum} እና {maximum} {currency} መካከል ያስገቡ።"
    if text.startswith("Confirm a request for ") and " via " in text:
        amount_and_currency, payout = text[22:].split(" via ", 1)
        details = payout.split("? Funds are reserved only after confirmation.", 1)[0]
        return f"የ{amount_and_currency} ጥያቄን በ{details} ለመጠየቅ ያረጋግጡ? ገንዘቡ የሚያዝው ካረጋገጡ በኋላ ብቻ ነው።"
    for phrase in sorted(_AMHARIC, key=len, reverse=True):
        if phrase in text:
            text = text.replace(phrase, _AMHARIC[phrase])
    return text


def translate_markup(markup: InlineKeyboardMarkup | None, telegram_user_id: int | None) -> InlineKeyboardMarkup | None:
    if markup is None or get_cached_language(telegram_user_id) != "am":
        return markup
    rows = []
    for row in markup.inline_keyboard:
        translated = []
        for button in row:
            values = button.to_dict()
            values["text"] = translate(button.text, telegram_user_id)
            translated.append(InlineKeyboardButton.de_json(values))
        rows.append(translated)
    return InlineKeyboardMarkup(rows)


async def reply_localized(message: Any, text: str, telegram_user_id: int | None, **kwargs: Any) -> Any:
    if "reply_markup" in kwargs:
        kwargs["reply_markup"] = translate_markup(kwargs["reply_markup"], telegram_user_id)
    return await message.reply_text(translate(text, telegram_user_id), **kwargs)


async def load_user_language(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    chat = update.effective_chat
    if not user or not chat or chat.type != "private" or user.id in _USER_LANGUAGES:
        return
    try:
        language = await context.application.bot_data["crm"].language(user.id)
    except Exception:
        language = "en"
    set_cached_language(user.id, language)
