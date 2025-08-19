import os
import re
import io
import asyncio
import logging
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, Document
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes
from telegram.constants import ParseMode

# Configure logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Bot Token - Replace with your bot token
BOT_TOKEN = "8459700617:AAGQpuXUFIcJXWvxk6GqLm1vR20ih5a8O6s"

# User Access Control System
AUTHORIZED_USERS = {
    # Format: user_id: {"name": "User Name", "expired": "YYYY-MM-DD", "role": "admin/user"}
    6753249126: {
        "name": "Owner", 
        "expired": "unlimited", 
        "role": "admin"
    },
    # Tambahkan user ID lainnya di sini
    5403435230: {
        "name": "Erashi", 
        "expired": "2025-09-15", 
        "role": "user"
    },
    1015178219: {
        "name": "Willi",
        "expired": "2025-09-15",
        "role": "user"
    },
    5751337701: {
        "name": "Ryujin",
        "expired": "2025-09-15",
        "role": "user"
    },
    7163405852: {
        "name": "Zyee",
        "expired": "2025-09-19",
        "role": "user"
    }
}

def check_user_access(user_id: int) -> Dict[str, Any]:
    """Check if user has access and return user info."""
    if user_id not in AUTHORIZED_USERS:
        return {"authorized": False, "reason": "not_authorized"}
    
    user_info = AUTHORIZED_USERS[user_id]
    
    # Check if user has unlimited access
    if user_info["expired"].lower() == "unlimited":
        return {
            "authorized": True, 
            "user_info": user_info,
            "days_remaining": "unlimited",
            "is_unlimited": True
        }
    
    # Check regular expiration
    try:
        expired_date = datetime.strptime(user_info["expired"], "%Y-%m-%d").date()
        current_date = datetime.now().date()
        
        if current_date > expired_date:
            return {"authorized": False, "reason": "expired", "expired_date": user_info["expired"]}
        
        return {
            "authorized": True, 
            "user_info": user_info,
            "days_remaining": (expired_date - current_date).days,
            "is_unlimited": False
        }
    except ValueError:
        # Handle invalid date format
        return {"authorized": False, "reason": "invalid_date"}


class VCFTools:
    @staticmethod
    def clean_text(text):
        """Remove non-ASCII characters from text."""
        return re.sub(r'[^\x00-\x7F]+', '', text)

    @staticmethod
    def parse_filename_with_number(filename):
        """
        Parse filename to extract base name and starting number.
        Supports formats like:
        - "(21) mantap" -> prefix="", suffix="mantap", start=21, format="prefix"
        - "mantap (21)" -> prefix="mantap", suffix="", start=21, format="suffix" 
        - "mantap (21) sekali" -> prefix="mantap", suffix="sekali", start=21, format="middle"
        """
        # Remove .vcf extension if present
        if filename.endswith('.vcf'):
            filename = filename[:-4]
        
        # Pattern to match (number) anywhere in the filename
        pattern = r'^(.*?)\s*\((\d+)\)\s*(.*)$'
        match = re.match(pattern, filename)
        
        if match:
            prefix = match.group(1).strip()  # Part before (number)
            number = int(match.group(2))     # The number in parentheses
            suffix = match.group(3).strip()  # Part after (number)
            
            if prefix and suffix:
                # Format: "mantap (21) sekali" -> "mantap 21 sekali"
                format_type = "middle"
            elif prefix and not suffix:
                # Format: "mantap (21)" -> "mantap 21"
                format_type = "suffix"
            elif not prefix and suffix:
                # Format: "(21) mantap" -> "21 mantap"
                format_type = "prefix"
            else:
                # Just "(21)" -> "contacts 21"
                prefix = "contacts"
                format_type = "suffix"
            
            return prefix, suffix, number, format_type
        else:
            # No (number) pattern found
            return filename, "", 1, "suffix"

    @staticmethod
    def generate_filename(base_name, file_number, format_type):
        """Generate filename based on format type and file number."""
        if format_type == "prefix":
            return f"{file_number} {base_name}"
        elif format_type == "middle":
            # For middle format, we need to split the base_name again
            # Since we joined prefix and suffix, we need to handle this carefully
            # For now, we'll place the number at the beginning for simplicity
            return f"{base_name} {file_number}"
        else:  # suffix (default)
            return f"{base_name} {file_number}"

    @staticmethod
    def normalize_content(content):
        """Normalize content to consistent string format."""
        if isinstance(content, bytearray):
            content = bytes(content)
        
        if isinstance(content, bytes):
            try:
                return content.decode('utf-8', errors='ignore')
            except Exception:
                return content.decode('latin-1', errors='ignore')
        
        return str(content) if content is not None else ""

    @staticmethod
    def txt_to_vcf(numbers, output_filename, split_size=None, country_code=None, start_counter=1, contact_name_template=None):
        """Convert text contacts to VCF format and return as bytes."""
        chunks = [numbers[i:i + split_size] for i in range(0, len(numbers), split_size)] if split_size else [numbers]
        
        vcf_files = []
        
        # Parse the filename to get prefix, suffix, starting number and format type
        prefix, suffix, file_start_counter, format_type = VCFTools.parse_filename_with_number(output_filename)
        contact_start_counter = start_counter
        
        # Calculate starting contact number for each chunk
        contacts_per_chunk = split_size if split_size else len(numbers)
        
        for idx, chunk in enumerate(chunks):
            if len(chunks) > 1:
                # Multiple files - generate filename based on format type
                current_file_number = file_start_counter + idx
                if format_type == "prefix":
                    # Format: "(21) mantap" -> "21 mantap.vcf", "22 mantap.vcf"
                    vcf_filename = f"{current_file_number} {suffix}.vcf"
                elif format_type == "middle":
                    # Format: "mantap (21) sekali" -> "mantap 21 sekali.vcf", "mantap 22 sekali.vcf"
                    vcf_filename = f"{prefix} {current_file_number} {suffix}.vcf"
                else:  # suffix (default)
                    # Format: "mantap (21)" -> "mantap 21.vcf", "mantap 22.vcf"
                    vcf_filename = f"{prefix} {current_file_number}.vcf"
            else:
                # Single file - use original logic with parsed format
                if file_start_counter != 1:  # If we found a (number) pattern
                    if format_type == "prefix":
                        vcf_filename = f"{file_start_counter} {suffix}.vcf"
                    elif format_type == "middle":
                        vcf_filename = f"{prefix} {file_start_counter} {suffix}.vcf"
                    else:  # suffix
                        vcf_filename = f"{prefix} {file_start_counter}.vcf"
                else:
                    # No number pattern found, use original filename
                    if format_type == "middle":
                        vcf_filename = f"{prefix} {suffix}.vcf"
                    else:
                        vcf_filename = f"{prefix}.vcf" if prefix else f"{suffix}.vcf"
            
            vcf_content = io.StringIO()
            
            # Calculate the starting counter for this chunk
            if len(chunks) > 1:
                # For multiple files, continue numbering from the contact start counter
                chunk_start_counter = contact_start_counter + (idx * contacts_per_chunk)
            else:
                # For single file, use the original logic
                chunk_start_counter = contact_start_counter
            
            counter = navy_counter = chunk_start_counter
            
            for name, number in chunk:
                name = VCFTools.clean_text(name)
                number = VCFTools.clean_text(number)
                
                vcf_content.write("BEGIN:VCARD\nVERSION:3.0\n")
                
                # Use custom name template if provided
                if contact_name_template:
                    contact_name = contact_name_template.replace("{counter}", f"{counter:03d}").replace("{number}", str(counter))
                    vcf_content.write(f"N:{contact_name};;;\nFN:{contact_name}\n")
                elif name == "NAVY":
                    vcf_content.write(f"N:{name} {navy_counter:03d};;;\nFN:{name} {navy_counter:03d}\n")
                    navy_counter += 1
                else:
                    vcf_content.write(f"N:{name} {counter:03d};;;\nFN:{name} {counter:03d}\n")
                
                counter += 1
                
                phone_number = f"+{country_code}{number.strip().lstrip('+')}" if country_code else f"+{number.strip().lstrip('+')}"
                vcf_content.write(f"TEL;TYPE=CELL:{phone_number}\nEND:VCARD\n")
            
            vcf_files.append((vcf_filename, vcf_content.getvalue().encode('utf-8')))
            vcf_content.close()
        
        return vcf_files

    @staticmethod
    def merge_vcf_files(vcf_contents, output_filename):
        """Merge multiple VCF contents into one."""
        merged_content = io.StringIO()
        
        for content in vcf_contents:
            content_str = VCFTools.normalize_content(content)
            merged_content.write(content_str)
        
        result = merged_content.getvalue().encode('utf-8')
        merged_content.close()
        return result

    @staticmethod
    def split_vcf(vcf_content, split_size, start_number=1, add_space=False, base_filename="split"):
        """Split a VCF content into smaller files."""
        content_str = VCFTools.normalize_content(vcf_content)
        
        contacts = []
        current_contact = []
        
        for line in content_str.splitlines():
            current_contact.append(line + '\n')
            if line.strip() == "END:VCARD":
                contacts.append(current_contact)
                current_contact = []
        
        vcf_files = []
        
        for idx in range(0, len(contacts), split_size):
            chunk = contacts[idx:idx + split_size]
            part_suffix = f"{start_number + (idx // split_size)}"
            space_str = " " if add_space else ""
            vcf_filename = f"{base_filename}{space_str}{part_suffix}.vcf"
            
            content = ''.join([line for contact in chunk for line in contact])
            vcf_files.append((vcf_filename, content.encode('utf-8')))
        
        return vcf_files

    @staticmethod
    def split_multiple_vcf_files(vcf_files_data, split_size, start_number=1, add_space=False):
        """Split multiple VCF files and return organized results."""
        results = []
        
        for filename, vcf_content in vcf_files_data:
            # Remove .vcf extension for base filename
            base_filename = filename[:-4] if filename.endswith('.vcf') else filename
            
            # Split this VCF file
            split_files = VCFTools.split_vcf(
                vcf_content, 
                split_size, 
                start_number, 
                add_space, 
                base_filename
            )
            
            results.extend(split_files)
        
        return results

    @staticmethod
    def vcf_to_txt(vcf_contents):
        """Convert VCF contents to TXT with phone numbers."""
        all_phone_numbers = []
        
        for vcf_content in vcf_contents:
            content_str = VCFTools.normalize_content(vcf_content)
            
            # Process each line to find phone numbers
            for line in content_str.splitlines():
                line = line.strip()
                if line.startswith("TEL"):
                    parts = line.split(":", 1)
                    if len(parts) == 2:
                        phone_number = parts[1].strip()
                        # Clean up the phone number
                        if phone_number:
                            all_phone_numbers.append(phone_number)
        
        # Join all phone numbers and return as bytes
        result = '\n'.join(all_phone_numbers)
        return result.encode('utf-8')

    @staticmethod
    def extract_whatsapp_group_ids(links):
        """Extract WhatsApp group links and return as text."""
        valid_links = []
        
        for link in links.splitlines():
            link = link.strip()
            if link and link.startswith("https://chat.whatsapp.com/"):
                valid_links.append(link)
        
        return '\n'.join(valid_links).encode('utf-8')

    @staticmethod
    def merge_txt_files_for_vcf(txt_contents):
        """Merge multiple TXT contents for VCF conversion, preserving format and structure."""
        merged_lines = []
        
        for txt_content in txt_contents:
            content_str = VCFTools.normalize_content(txt_content)
            
            # Add each line from the file, preserving structure
            for line in content_str.splitlines():
                line = line.strip()
                if line:  # Only add non-empty lines
                    merged_lines.append(line)
        
        return '\n'.join(merged_lines)

class VCFTelegramBot:
    def __init__(self):
        self.user_data: Dict[int, Dict[str, Any]] = {}
        self.user_files: Dict[int, List[tuple]] = {}

    def get_main_menu(self):
        """Create main menu keyboard."""
        keyboard = [
            [
                InlineKeyboardButton("📝 TXT to VCF", callback_data="txt_to_vcf"),
                InlineKeyboardButton("✂️ Split VCF", callback_data="split_vcf")
            ],
            [
                InlineKeyboardButton("🔗 Merge VCF", callback_data="merge_vcf"),
                InlineKeyboardButton("📄 VCF to TXT", callback_data="vcf_to_txt")
            ],
            [
                InlineKeyboardButton("📞 WhatsApp Links", callback_data="whatsapp_links"),
                InlineKeyboardButton("ℹ️ Help", callback_data="help")
            ],
            [
                InlineKeyboardButton("👤 My Account", callback_data="my_account")
            ]
        ]
        return InlineKeyboardMarkup(keyboard)

    def get_unauthorized_menu(self):
        """Create menu for unauthorized users."""
        keyboard = [
            [InlineKeyboardButton("📞 Contact Admin", url="https://t.me/your_admin_username")]
        ]
        return InlineKeyboardMarkup(keyboard)

    async def check_authorization(self, update: Update)  -> bool:
        """Check if user is authorized to use the bot."""
        user_id = update.effective_user.id
        access_info = check_user_access(user_id)
        
        if not access_info["authorized"]:
            if access_info["reason"] == "not_authorized":
                await update.effective_message.reply_text(
                    "❌ **Akses Ditolak**\n\n"
                    "Anda tidak memiliki akses untuk menggunakan bot ini.\n"
                    "Silakan hubungi admin untuk mendapatkan akses.\n\n"
                    f"Your ID: `{user_id}`",
                    reply_markup=self.get_unauthorized_menu(),
                    parse_mode=ParseMode.MARKDOWN
                )
            elif access_info["reason"] == "expired":
                await update.effective_message.reply_text(
                    "⏰ **Akses Expired**\n\n"
                    f"Akses Anda telah expired pada: **{access_info['expired_date']}**\n"
                    "Silakan hubungi admin untuk memperpanjang akses.\n\n"
                    f"Your ID: `{user_id}`",
                    reply_markup=self.get_unauthorized_menu(),
                    parse_mode=ParseMode.MARKDOWN
                )
            elif access_info["reason"] == "invalid_date":
                await update.effective_message.reply_text(
                    "❌ **Error Konfigurasi**\n\n"
                    "Terjadi kesalahan pada konfigurasi akses Anda.\n"
                    "Silakan hubungi admin.\n\n"
                    f"Your ID: `{user_id}`",
                    reply_markup=self.get_unauthorized_menu(),
                    parse_mode=ParseMode.MARKDOWN
                )
            return False
        
        return True

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Start command handler."""
        # Check authorization first
        if not await self.check_authorization(update):
            return
        
        user_id = update.effective_user.id
        access_info = check_user_access(user_id)
        user_info = access_info["user_info"]
        days_remaining = access_info["days_remaining"]
        is_unlimited = access_info.get("is_unlimited", False)
        
        self.user_data[user_id] = {}
        self.user_files[user_id] = []
        
        # Status message berdasarkan jenis akses
        if is_unlimited:
            status_msg = "\n🌟 **Akses Unlimited - Tanpa Batas Waktu!**"
            expired_text = "**Unlimited Access**"
        else:
            expired_text = user_info['expired']
            if days_remaining <= 7:
                status_msg = f"\n⚠️ **Akses akan expired dalam {days_remaining} hari!**"
            elif days_remaining <= 30:
                status_msg = f"\n🔔 **Akses tersisa {days_remaining} hari**"
            else:
                status_msg = ""
        
        welcome_text = f"""
    🔧 **VCF Tools Bot** 🔧

    Selamat datang **{user_info['name']}**! ({user_info['role'].title()})
    Expired: {expired_text}{status_msg}

    Bot ini dapat membantu Anda untuk:

    📝 **TXT to VCF** - Konversi nomor telepon ke format VCF (Mendukung multiple file)
    ✂️ **Split VCF** - Bagi file VCF menjadi beberapa bagian (Mendukung multiple file)
    🔗 **Merge VCF** - Gabungkan beberapa file VCF
    📄 **VCF to TXT** - Ekstrak nomor dari VCF ke TXT
    📞 **WhatsApp Links** - Ekstrak link grup WhatsApp

    Pilih fitur yang ingin Anda gunakan:
        """
        
        await update.message.reply_text(
            welcome_text,
            reply_markup=self.get_main_menu(),
            parse_mode=ParseMode.MARKDOWN
        )
    
    async def button_handler(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle button callbacks."""
        # Check authorization first
        if not await self.check_authorization(update):
            return
        
        query = update.callback_query
        await query.answer()
        
        user_id = query.from_user.id
        data = query.data
        
        if user_id not in self.user_data:
            self.user_data[user_id] = {}
        
        if data == "main_menu":
            await self.show_main_menu(query)
        elif data == "txt_to_vcf":
            await self.start_txt_to_vcf(query)
        elif data == "split_vcf":
            await self.start_split_vcf(query)
        elif data == "merge_vcf":
            await self.start_merge_vcf(query)
        elif data == "vcf_to_txt":
            await self.start_vcf_to_txt(query)
        elif data == "whatsapp_links":
            await self.start_whatsapp_links(query)
        elif data == "help":
            await self.show_help(query)
        elif data == "my_account":
            await self.show_account_info(query)
        elif data == "process_vcf_simple":
            await self.process_vcf_simple(query)
        elif data == "process_vcf_advanced":
            await self.ask_vcf_parameters(query)

    async def show_account_info(self, query):
        """Show user account information."""
        user_id = query.from_user.id
        access_info = check_user_access(user_id)
        
        if not access_info["authorized"]:
            await query.edit_message_text("❌ Akses tidak valid.")
            return
        
        user_info = access_info["user_info"]
        days_remaining = access_info["days_remaining"]
        is_unlimited = access_info.get("is_unlimited", False)
        
        keyboard = [[InlineKeyboardButton("🔙 Kembali", callback_data="main_menu")]]
        
        # Status badge dan informasi berdasarkan jenis akses
        if is_unlimited:
            status = "🌟 Unlimited"
            expired_display = "Unlimited Access"
            days_display = "∞ (Unlimited)"
        else:
            expired_display = user_info['expired']
            days_display = f"{days_remaining} days"
            if days_remaining > 30:
                status = "🟢 Active"
            elif days_remaining > 7:
                status = "🟡 Warning"
            else:
                status = "🔴 Critical"
        
        text = f"""
    👤 **Account Information**

    **Name:** {user_info['name']}
    **Role:** {user_info['role'].title()}
    **User ID:** `{user_id}`
    **Status:** {status}
    **Expired Date:** {expired_display}
    **Days Remaining:** {days_display}

    **Features Access:**
    ✅ TXT to VCF Converter
    ✅ VCF File Splitter  
    ✅ VCF File Merger
    ✅ VCF to TXT Converter
    ✅ WhatsApp Links Extractor
    ✅ Custom Contact Names
    ✅ Multiple Files Processing
    {"✅ **Unlimited Access Privilege**" if is_unlimited else ""}

    **Usage Statistics:**
    📊 Session files: {len(self.user_files.get(user_id, []))}
    📈 Current mode: {self.user_data.get(user_id, {}).get('mode', 'None')}
        """
        
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def show_main_menu(self, query):
        """Show main menu."""
        welcome_text = """
🔧 **VCF Tools Bot** 🔧

Pilih fitur yang ingin Anda gunakan:
        """
        
        await query.edit_message_text(
            welcome_text,
            reply_markup=self.get_main_menu(),
            parse_mode=ParseMode.MARKDOWN
        )

    async def start_txt_to_vcf(self, query):
        """Start TXT to VCF conversion process."""
        user_id = query.from_user.id
        self.user_data[user_id] = {"mode": "txt_to_vcf", "step": "input"}
        self.user_files[user_id] = []  # Initialize user files for TXT to VCF
        
        keyboard = [[InlineKeyboardButton("🔙 Kembali", callback_data="main_menu")]]
        
        text = """
📝 **TXT to VCF Converter** *(Enhanced)*

Silakan kirim:
1. **Satu atau beberapa file TXT** yang berisi nomor telepon, atau
2. **Tulis nomor telepon langsung** (satu nomor per baris)

**Jika mengirim multiple file:**
- Kirim file TXT satu per satu
- Ketik **"done"** atau **"selesai"** setelah selesai upload
- Bot akan menggabungkan semua file terlebih dahulu

**Format yang didukung:**
- Satu nomor per baris
- Dengan atau tanpa kode negara
- Bisa dicampur dengan nama kontak

**Contoh:**
```
ADMIN=John Doe
+628123456789
NAVY=Water Army
628987654321
MEMBER=Regular Contact
08123456789
```"""
        
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def start_split_vcf(self, query):
        """Start Split VCF process with multiple file support."""
        user_id = query.from_user.id
        self.user_data[user_id] = {"mode": "split_vcf", "step": "input"}
        self.user_files[user_id] = []  # Initialize for multiple files
        
        keyboard = [[InlineKeyboardButton("🔙 Kembali", callback_data="main_menu")]]
        
        text = """
✂️ **Split VCF Files** (Mendukung Multiple Files!)

Silakan kirim satu atau beberapa file VCF yang ingin Anda bagi menjadi beberapa bagian.

**Untuk Multiple Files:**
- Kirim file VCF satu per satu
- Ketik **"done"** atau **"selesai"** setelah selesai upload
- Setiap file akan di-split secara terpisah dengan nama yang berbeda

**Untuk Single File:**
- Kirim 1 file VCF saja
- Langsung lanjut ke pengaturan parameter

Setelah mengirim file, Anda akan diminta untuk:
- Jumlah kontak per file
- Nomor awal file  
- Apakah ingin menambahkan spasi pada nama file
        """
        
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def start_merge_vcf(self, query):
        """Start Merge VCF process."""
        user_id = query.from_user.id
        self.user_data[user_id] = {"mode": "merge_vcf", "step": "input"}
        self.user_files[user_id] = []
        
        keyboard = [[InlineKeyboardButton("🔙 Kembali", callback_data="main_menu")]]
        
        text = """
🔗 **Merge VCF Files**

Silakan kirim beberapa file VCF yang ingin Anda gabungkan.

Kirim file VCF satu per satu, lalu ketik "done" atau "selesai" ketika sudah selesai mengirim semua file.
        """
        
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def start_vcf_to_txt(self, query):
        """Start VCF to TXT process."""
        user_id = query.from_user.id
        self.user_data[user_id] = {"mode": "vcf_to_txt", "step": "input"}
        self.user_files[user_id] = []
        
        keyboard = [[InlineKeyboardButton("🔙 Kembali", callback_data="main_menu")]]
        
        text = """
📄 **VCF to TXT Converter**

Silakan kirim file VCF yang ingin Anda konversi ke format TXT.

Bot akan mengekstrak semua nomor telepon dari file VCF dan menyimpannya dalam format TXT.

Anda bisa mengirim beberapa file VCF sekaligus. Ketik "done" atau "selesai" ketika sudah selesai.
        """
        
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def start_whatsapp_links(self, query):
        """Start WhatsApp links extraction."""
        user_id = query.from_user.id
        self.user_data[user_id] = {"mode": "whatsapp_links", "step": "input"}
        
        keyboard = [[InlineKeyboardButton("🔙 Kembali", callback_data="main_menu")]]
        
        text = """
📞 **WhatsApp Group Links Extractor**

Silakan kirim link grup WhatsApp (satu per baris) atau file TXT yang berisi link-link tersebut.

Format yang didukung:
```
https://chat.whatsapp.com/xxxxxxxxxxxxxxx
https://chat.whatsapp.com/yyyyyyyyyyyyyyy
```

Bot akan memfilter dan menyimpan hanya link yang valid.
        """
        
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def show_help(self, query):
        """Show help information."""
        keyboard = [[InlineKeyboardButton("🔙 Kembali", callback_data="main_menu")]]
        
        text = """
ℹ️ **Help - VCF Tools Bot Enhanced**

**Format File yang Didukung:**
• VCF (vCard) - File kontak
• TXT - File teks biasa

**Fitur Utama:**

📝 **TXT to VCF** *(Enhanced)*
- Konversi nomor telepon dari TXT ke VCF
- **Mendukung multiple file TXT** (akan digabung otomatis)
- **NEW: Custom contact names** dengan template
- Mendukung kode negara
- Bisa menambahkan nama kontak khusus (ADMIN, NAVY, MEMBER)
- Bisa membagi hasil menjadi beberapa file

**Parameter baru untuk nama kontak:**
• `name=Customer {counter}` → Customer 001, Customer 002
• `name=Contact {number}` → Contact 1, Contact 2  
• `name=User ABC {counter}` → User ABC 001, User ABC 002

**Format nama file yang didukung:**
• `(21) mantap split=150` → `21 mantap.vcf`, `22 mantap.vcf`
• `mantap (21) split=110` → `mantap 21.vcf`, `mantap 22.vcf`
• `mantap (21) sekali split=140` → `mantap 21 sekali.vcf`, `mantap 22 sekali.vcf`

**Contoh parameter lengkap:**
```
MyContacts (1) country=62 split=100 name=Customer {counter}
Business (5) Pro country=62 split=50 start=10 name=Client ABC {number}
```

✂️ **Split VCF**
- **Mendukung multiple file VCF!**
- Bagi file VCF besar menjadi beberapa file kecil
- Atur jumlah kontak per file
- Atur penomoran file
- Setiap file input akan menghasilkan set file split terpisah

🔗 **Merge VCF**
- Gabungkan beberapa file VCF menjadi satu

📄 **VCF to TXT**
- Ekstrak nomor telepon dari file VCF
- Hasil dalam format TXT

📞 **WhatsApp Links**
- Filter link grup WhatsApp yang valid
- Simpan dalam format TXT

🔐 **Security Features**
- User access control dengan ID tertentu
- Expired date untuk setiap user
- Role-based access (admin/user)
- Session management

**Tips:**
• File maksimal 20MB per file
• Bot memproses file secara otomatis
• Untuk TXT to VCF: bisa upload multiple file, bot akan gabung otomatis
• **Untuk Split VCF: bisa upload multiple file, setiap file di-split terpisah**
• Gunakan template nama yang konsisten untuk hasil terbaik
• Akses terbatas - hubungi admin jika expired

**Template Variables:**
• `{counter}` - Nomor urut dengan leading zero (001, 002, 003)
• `{number}` - Nomor urut tanpa leading zero (1, 2, 3)

Hubungi @your_admin_username jika ada pertanyaan.
        """
        
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def handle_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle text messages and documents."""
        # Check authorization first
        if not await self.check_authorization(update):
            return
            
        user_id = update.effective_user.id
        
        if user_id not in self.user_data:
            await update.message.reply_text(
                "Silakan mulai dengan perintah /start",
                reply_markup=self.get_main_menu()
            )
            return
        
        if update.message.text:
            await self.handle_text(update, context)

    async def handle_document(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle document uploads."""
        # Check authorization first
        if not await self.check_authorization(update):
            return
            
        user_id = update.effective_user.id
        document = update.message.document
        
        if user_id not in self.user_data:
            await update.message.reply_text(
                "Silakan mulai dengan perintah /start",
                reply_markup=self.get_main_menu()
            )
            return
        
        if document.file_size > 20 * 1024 * 1024:  # 20MB limit
            await update.message.reply_text("❌ File terlalu besar. Maksimal 20MB.")
            return
        
        try:
            # Download file
            file = await context.bot.get_file(document.file_id)
            file_content = await file.download_as_bytearray()
            
            user_mode = self.user_data[user_id].get("mode")
            
            if user_mode == "txt_to_vcf":
                await self.add_file_for_processing(update, file_content, document.file_name, "TXT untuk konversi VCF")
            elif user_mode == "split_vcf":
                await self.add_file_for_processing(update, file_content, document.file_name, "VCF untuk split")
            elif user_mode in ["merge_vcf", "vcf_to_txt"]:
                file_type = "VCF" if user_mode == "merge_vcf" else "VCF untuk konversi TXT"
                await self.add_file_for_processing(update, file_content, document.file_name, file_type)
            elif user_mode == "whatsapp_links":
                await self.process_whatsapp_links_file(update, file_content, document.file_name)
        except Exception as e:
            logger.error(f"Error handling document: {str(e)}")
            await update.message.reply_text(f"❌ Error memproses file: {str(e)}")

    async def add_file_for_processing(self, update, file_content, filename, file_type):
        """Generic method to add files for processing."""
        user_id = update.effective_user.id
        
        if user_id not in self.user_files:
            self.user_files[user_id] = []
        
        try:
            # Convert bytearray to bytes if needed
            if isinstance(file_content, bytearray):
                file_content = bytes(file_content)
            
            # For TXT files, verify it's a text file
            if "TXT" in file_type:
                text_content = VCFTools.normalize_content(file_content)
            # For VCF files, verify it's a valid VCF file
            elif "VCF" in file_type:
                test_content = VCFTools.normalize_content(file_content)
                if "BEGIN:VCARD" not in test_content and "TEL:" not in test_content:
                    await update.message.reply_text(f"⚠️ File {filename} mungkin bukan file VCF yang valid.")
            
            self.user_files[user_id].append((filename, file_content))
            
            # Special handling for split VCF - check if single file for immediate processing
            if "split" in file_type.lower() and len(self.user_files[user_id]) == 1:
                await update.message.reply_text(
                    f"✅ File **{filename}** ditambahkan untuk {file_type.lower()}.\n"
                    f"📁 Total file: **{len(self.user_files[user_id])}**\n\n"
                    "🔹 Kirim file lainnya untuk di-split bersamaan, atau\n"
                    "🔹 Ketik **'done'** atau **'selesai'** untuk memproses semua file",
                    parse_mode=ParseMode.MARKDOWN
                )
            else:
                await update.message.reply_text(
                    f"✅ File **{filename}** ditambahkan untuk {file_type.lower()}.\n"
                    f"📁 Total file: **{len(self.user_files[user_id])}**\n\n"
                    "🔹 Kirim file lainnya untuk digabungkan, atau\n"
                    "🔹 Ketik **'done'** atau **'selesai'** untuk memproses semua file",
                    parse_mode=ParseMode.MARKDOWN
                )
            
        except Exception as e:
            await update.message.reply_text(f"❌ Error memproses file: {str(e)}")
            logger.error(f"Error in add_file_for_processing: {str(e)}")

    async def handle_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle text messages."""
        user_id = update.effective_user.id
        text = update.message.text.strip()
        
        user_mode = self.user_data[user_id].get("mode")
        user_step = self.user_data[user_id].get("step")
        
        if text.lower() in ["done", "selesai"]:
            if user_mode == "txt_to_vcf":
                await self.process_txt_to_vcf_from_files(update)
            elif user_mode == "split_vcf":
                await self.ask_split_parameters_for_multiple_files(update)
            elif user_mode == "merge_vcf":
                await self.process_merge_vcf(update)
            elif user_mode == "vcf_to_txt":
                await self.process_vcf_to_txt(update)
        elif user_mode == "txt_to_vcf" and user_step == "input":
            await self.process_txt_to_vcf_text(update, text)
        elif user_mode == "txt_to_vcf" and user_step == "vcf_params":
            await self.process_vcf_parameters(update, text)
        elif user_mode == "whatsapp_links":
            await self.process_whatsapp_links_text(update, text)
        elif user_mode == "split_vcf" and user_step == "split_size":
            await self.process_split_parameters_multiple(update, text)

    async def ask_split_parameters_for_multiple_files(self, update):
        """Ask for split parameters when multiple VCF files are ready."""
        user_id = update.effective_user.id
        
        if user_id not in self.user_files or not self.user_files[user_id]:
            await update.message.reply_text("❌ Tidak ada file VCF untuk di-split.")
            return
        
        file_count = len(self.user_files[user_id])
        file_names = [name for name, _ in self.user_files[user_id]]
        file_list = ', '.join(file_names[:3]) + (f" dan {file_count-3} file lainnya" if file_count > 3 else "")
        
        self.user_data[user_id]["step"] = "split_size"
        
        await update.message.reply_text(
            f"✅ Siap memproses **{file_count} file VCF**:\n{file_list}\n\n"
            "Silakan kirim parameter pembagian dalam format:\n"
            "`jumlah_per_file nomor_awal [spasi]`\n\n"
            "Contoh:\n"
            "• `100 1` - 100 kontak per file, mulai nomor 1\n"
            "• `50 1 spasi` - 50 kontak per file, mulai nomor 1, dengan spasi\n\n"
            "**Catatan:** Setiap file input akan menghasilkan set file split terpisah dengan nama berdasarkan file asli.",
            parse_mode=ParseMode.MARKDOWN
        )

    async def process_split_parameters_multiple(self, update, text):
        """Process split parameters for multiple files."""
        user_id = update.effective_user.id
        
        try:
            parts = text.strip().split()
            
            if len(parts) < 2:
                await update.message.reply_text("❌ Format salah. Gunakan: `jumlah_per_file nomor_awal [spasi]`", parse_mode=ParseMode.MARKDOWN)
                return
            
            split_size = int(parts[0])
            start_number = int(parts[1])
            add_space = len(parts) > 2 and parts[2].lower() == "spasi"
            
            if split_size <= 0:
                await update.message.reply_text("❌ Jumlah per file harus lebih dari 0.")
                return
                
            if start_number < 1:
                await update.message.reply_text("❌ Nomor awal harus minimal 1.")
                return
            
            vcf_files_data = self.user_files[user_id]
            
            if not vcf_files_data:
                await update.message.reply_text("❌ Tidak ada file VCF untuk diproses.")
                return
            
            total_split_files = 0
            
            # Process each VCF file separately
            for original_filename, vcf_content in vcf_files_data:
                try:
                    # Create base filename without extension
                    base_filename = original_filename[:-4] if original_filename.endswith('.vcf') else original_filename
                    
                    # Split this specific file
                    vcf_files = VCFTools.split_vcf(vcf_content, split_size, start_number, add_space, base_filename)
                    
                    if vcf_files:
                        await update.message.reply_text(f"📁 **{original_filename}** → {len(vcf_files)} file split")
                        
                        # Send split files for this original file
                        for filename, content in vcf_files:
                            await update.message.reply_document(
                                document=io.BytesIO(content),
                                filename=filename
                            )
                        
                        total_split_files += len(vcf_files)
                    
                except Exception as e:
                    await update.message.reply_text(f"❌ Error memproses {original_filename}: {str(e)}")
                    logger.error(f"Error splitting file {original_filename}: {str(e)}")
            
            # Final summary
            await update.message.reply_text(
                f"✅ **Proses Split Selesai!**\n"
                f"📁 File input: {len(vcf_files_data)}\n"
                f"📄 Total file hasil: {total_split_files}\n"
                f"🔧 Parameter: {split_size} kontak per file, mulai nomor {start_number}" + 
                (", dengan spasi" if add_space else "")
            )
            
            # Reset user data
            self.user_data[user_id] = {}
            self.user_files[user_id] = []
            
        except ValueError:
            await update.message.reply_text("❌ Parameter harus berupa angka yang valid.")
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)}")
            logger.error(f"Error in process_split_parameters_multiple: {str(e)}")

    async def process_txt_to_vcf_from_files(self, update):
        """Process TXT to VCF from multiple files."""
        user_id = update.effective_user.id
        
        if user_id not in self.user_files or not self.user_files[user_id]:
            await update.message.reply_text("❌ Tidak ada file TXT untuk diproses.")
            return
        
        try:
            # Merge all TXT files
            txt_contents = []
            for filename, content in self.user_files[user_id]:
                txt_contents.append(content)
            
            merged_content = VCFTools.merge_txt_files_for_vcf(txt_contents)
            
            await self.process_txt_to_vcf_content(update, merged_content, from_files=True)
            
        except Exception as e:
            await update.message.reply_text(f"❌ Error menggabungkan file: {str(e)}")
            logger.error(f"Error in process_txt_to_vcf_from_files: {str(e)}")

    async def process_txt_to_vcf_text(self, update, text_content):
        """Process text input for VCF conversion."""
        await self.process_txt_to_vcf_content(update, text_content)

    async def process_txt_to_vcf_content(self, update, text_content, from_files=False):
        """Process content for TXT to VCF conversion."""
        user_id = update.effective_user.id
        
        # Parse numbers
        numbers = []
        current_name = "CTC"
        
        for line in text_content.splitlines():
            line = line.strip()
            if not line:
                continue
                
            # Check for name assignments
            if "=" in line:
                keyword, custom_name = map(str.strip, line.split("=", 1))
                if keyword.upper() in {"ADMIN", "NAVY", "MEMBER", "管理", "水军", "管理员", "客户资料"}:
                    current_name = custom_name
                continue
            elif line.upper() in ["ADMIN", "NAVY", "MEMBER", "管理", "水军", "管理员", "客户资料"]:
                current_name = line.upper()
                if current_name in ["管理", "管理员"]:
                    current_name = "ADMIN"
                elif current_name == "水军":
                    current_name = "NAVY"
                elif current_name in ["客户资料"]:
                    current_name = "CTC"
                continue
            
            # Extract phone number
            phone_match = re.search(r'\b(\+?(?:\d[\s\-]*){10,})\b', line)
            if phone_match:
                phone_number = re.sub(r'[^\d+]', '', phone_match.group(1))
                numbers.append((current_name, phone_number))
        
        if not numbers:
            await update.message.reply_text("❌ Tidak ditemukan nomor telepon yang valid.")
            return
        
        # Create success message
        file_info = ""
        if from_files:
            file_count = len(self.user_files[user_id])
            file_names = [name for name, _ in self.user_files[user_id]]
            file_info = f"\n📁 **{file_count} file digabungkan:** {', '.join(file_names[:3])}" + (f" dan {file_count-3} file lainnya" if file_count > 3 else "")
        
        # Ask for additional parameters
        keyboard = [
            [InlineKeyboardButton("🔄 Proses Sekarang", callback_data="process_vcf_simple")],
            [InlineKeyboardButton("⚙️ Atur Parameter", callback_data="process_vcf_advanced")],
            [InlineKeyboardButton("🔙 Kembali", callback_data="main_menu")]
        ]
        
        self.user_data[user_id]["numbers"] = numbers
        
        await update.message.reply_text(
            f"✅ Ditemukan **{len(numbers)}** nomor telepon.{file_info}\n\n"
            "Pilih cara pemrosesan:",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def process_merge_vcf(self, update):
        """Process VCF file merging."""
        user_id = update.effective_user.id
        
        if user_id not in self.user_files or not self.user_files[user_id]:
            await update.message.reply_text("❌ Tidak ada file VCF untuk digabungkan.")
            return
        
        try:
            vcf_contents = [content for _, content in self.user_files[user_id]]
            merged_content = VCFTools.merge_vcf_files(vcf_contents, "merged.vcf")
            
            await update.message.reply_text(f"✅ {len(self.user_files[user_id])} file VCF berhasil digabungkan.")
            
            await update.message.reply_document(
                document=io.BytesIO(merged_content),
                filename="merged.vcf"
            )
            
            # Reset user files
            self.user_files[user_id] = []
            self.user_data[user_id] = {}
            
        except Exception as e:
            await update.message.reply_text(f"❌ Error menggabungkan file: {str(e)}")
            logger.error(f"Error in process_merge_vcf: {str(e)}")

    async def process_vcf_to_txt(self, update):
        """Process VCF to TXT conversion."""
        user_id = update.effective_user.id
        
        if user_id not in self.user_files or not self.user_files[user_id]:
            await update.message.reply_text("❌ Tidak ada file VCF untuk dikonversi.")
            return
        
        try:
            vcf_contents = [content for _, content in self.user_files[user_id]]
            txt_content = VCFTools.vcf_to_txt(vcf_contents)
            
            # Count phone numbers
            phone_count = len([line for line in txt_content.decode('utf-8').splitlines() if line.strip()])
            
            await update.message.reply_text(f"✅ {len(self.user_files[user_id])} file VCF berhasil dikonversi.\nTotal nomor: {phone_count}")
            
            await update.message.reply_document(
                document=io.BytesIO(txt_content),
                filename=f"extracted_{phone_count}_numbers.txt"
            )
            
            # Reset user files
            self.user_files[user_id] = []
            self.user_data[user_id] = {}
            
        except Exception as e:
            await update.message.reply_text(f"❌ Error konversi file: {str(e)}")
            logger.error(f"Error in process_vcf_to_txt: {str(e)}")

    async def process_whatsapp_links_file(self, update, file_content, filename):
        """Process WhatsApp links from file."""
        try:
            text_content = VCFTools.normalize_content(file_content)
            await self.process_whatsapp_links_content(update, text_content)
        except Exception as e:
            await update.message.reply_text(f"❌ Error memproses file: {str(e)}")
            logger.error(f"Error in process_whatsapp_links_file: {str(e)}")

    async def process_whatsapp_links_text(self, update, text_content):
        """Process WhatsApp links from text."""
        await self.process_whatsapp_links_content(update, text_content)

    async def process_whatsapp_links_content(self, update, text_content):
        """Process WhatsApp links content."""
        user_id = update.effective_user.id
        
        try:
            result_content = VCFTools.extract_whatsapp_group_ids(text_content)
            
            valid_links = [line for line in result_content.decode('utf-8').splitlines() if line.strip()]
            
            if not valid_links:
                await update.message.reply_text("❌ Tidak ditemukan link WhatsApp yang valid.")
                return
            
            await update.message.reply_text(f"✅ Ditemukan {len(valid_links)} link WhatsApp yang valid.")
            
            await update.message.reply_document(
                document=io.BytesIO(result_content),
                filename="whatsapp_links.txt"
            )
            
            # Reset user data
            self.user_data[user_id] = {}
            
        except Exception as e:
            await update.message.reply_text(f"❌ Error memproses link: {str(e)}")
            logger.error(f"Error in process_whatsapp_links_content: {str(e)}")

    async def process_vcf_simple(self, query):
        """Process VCF with simple settings."""
        user_id = query.from_user.id
        numbers = self.user_data[user_id].get("numbers", [])
        
        if not numbers:
            await query.edit_message_text("❌ Tidak ada nomor untuk diproses.")
            return
        
        try:
            vcf_files = VCFTools.txt_to_vcf(numbers, "contacts.vcf")
            
            await query.edit_message_text(f"✅ Berhasil membuat file VCF dengan {len(numbers)} kontak.")
            
            for filename, content in vcf_files:
                await query.message.reply_document(
                    document=io.BytesIO(content),
                    filename=filename
                )
            
            # Reset user data and files
            self.user_data[user_id] = {}
            if user_id in self.user_files:
                self.user_files[user_id] = []
            
        except Exception as e:
            await query.edit_message_text(f"❌ Error membuat VCF: {str(e)}")
            logger.error(f"Error in process_vcf_simple: {str(e)}")

    async def ask_vcf_parameters(self, query):
        """Ask for VCF parameters."""
        user_id = query.from_user.id
        self.user_data[user_id]["step"] = "vcf_params"
        
        text = """
    ⚙️ **Parameter Lanjutan VCF** *(Enhanced)*

    **Parameter yang tersedia:**
    • `country=XX` - Kode negara (contoh: country=62)
    • `split=XXX` - Jumlah kontak per file (contoh: split=100)
    • `start=X` - Nomor awal kontak (contoh: start=1)
    • `name=Template` - **NEW!** Template nama kontak (otomatis ditambah nomor urut)

    **Contoh penggunaan lengkap:**
    • `MyContacts name=Kang File split=150` → file "MyContacts.vcf" dengan nama "Kang File 001", "Kang File 002", dst.

    • `(5) MyContacts name=Customer split=100` → file "5 MyContacts.vcf" dengan nama "Customer 001", "Customer 002", dst.

    • `MyContacts (22) name=Client ABC country=62 split=50` → file "MyContacts 22.vcf" dengan nama "Client ABC 001", dst.

    • `manjiw (34) sekali name=Kang File split=150` → file "manjiw 34 sekali.vcf" dengan nama "Kang File 001", "Kang File 002", dst.

    **Format nama file yang didukung:**
    • `(21) mantap` → `21 mantap.vcf`
    • `mantap (21)` → `mantap 21.vcf`  
    • `mantap (21) sekali` → `mantap 21 sekali.vcf`
        """
        
        keyboard = [[InlineKeyboardButton("🔙 Kembali", callback_data="main_menu")]]
        
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def process_vcf_parameters(self, update, text):
        """Process VCF parameters from user input."""
        user_id = update.effective_user.id
        numbers = self.user_data[user_id].get("numbers", [])
        
        if not numbers:
            await update.message.reply_text("❌ Tidak ada nomor untuk diproses.")
            return
        
        try:
            # Parse parameters dengan regex untuk menangani value yang mengandung spasi
            import re
            
            # Extract key=value parameters first
            param_pattern = r'(\w+)=([^=]+?)(?=\s+\w+=|$)'
            param_matches = re.findall(param_pattern, text)
            
            # Remove all key=value pairs from text to get filename
            filename_text = text
            for key, value in param_matches:
                filename_text = re.sub(rf'{key}={re.escape(value.strip())}', '', filename_text)
            
            # Clean up filename (remove extra spaces)
            filename = re.sub(r'\s+', ' ', filename_text.strip())
            
            if not filename:
                await update.message.reply_text("❌ Nama file tidak boleh kosong.")
                return
            
            # Parse parameters
            country_code = None
            split_size = None
            start_counter = 1
            contact_name_template = None
            
            for key, value in param_matches:
                key = key.lower().strip()
                value = value.strip()
                
                if key == 'country' and value.isdigit():
                    country_code = value
                elif key == 'split' and value.isdigit():
                    split_size = int(value)
                elif key == 'start' and value.isdigit():
                    start_counter = int(value)
                elif key == 'name' and value:
                    # Jika tidak ada {counter} atau {number}, tambahkan default {counter}
                    if '{counter}' not in value and '{number}' not in value:
                        contact_name_template = f"{value} {{counter}}"  # Default tambahkan counter
                    else:
                        contact_name_template = value
                else:
                    await update.message.reply_text(f"❌ Parameter tidak valid: {key}={value}")
                    return
            
            # Jika tidak ada parameter key=value, coba parse format lama
            if not param_matches:
                params = text.strip().split()
                
                if len(params) < 1:
                    await update.message.reply_text("❌ Minimal harus ada nama file.")
                    return
                
                # Extract filename (everything before numeric parameters)
                filename_parts = []
                param_start_idx = len(params)
                
                for i, param in enumerate(params):
                    if param.isdigit() and i > 0:  # Start of numeric parameters
                        param_start_idx = i
                        break
                    filename_parts.append(param)
                
                filename = ' '.join(filename_parts)
                
                # Parse old format numeric parameters
                numeric_params = [p for p in params[param_start_idx:] if p.isdigit()]
                
                if len(numeric_params) >= 1:
                    first_num = int(numeric_params[0])
                    if first_num <= 999 and len(numeric_params) == 1:
                        if first_num < 100:
                            country_code = numeric_params[0]
                        else:
                            split_size = first_num
                    elif len(numeric_params) >= 2:
                        country_code = numeric_params[0]
                        split_size = int(numeric_params[1])
                        if len(numeric_params) >= 3:
                            start_counter = int(numeric_params[2])
                    else:
                        split_size = first_num
            
            # Validate parameters
            if split_size and split_size <= 0:
                await update.message.reply_text("❌ Split size harus lebih dari 0.")
                return
            
            if start_counter <= 0:
                await update.message.reply_text("❌ Start number harus lebih dari 0.")
                return
            
            # Create VCF files
            vcf_files = VCFTools.txt_to_vcf(
                numbers, 
                f"{filename}.vcf", 
                split_size, 
                country_code, 
                start_counter,
                contact_name_template
            )
            
            # Prepare info message
            info_parts = []
            if country_code:
                info_parts.append(f"Kode negara: +{country_code}")
            if split_size:
                info_parts.append(f"Split: {split_size} kontak per file")
            if start_counter != 1:
                info_parts.append(f"Mulai dari: {start_counter}")
            if contact_name_template:
                info_parts.append(f"Template: {contact_name_template}")
            
            # Show filename format info
            prefix, suffix, file_start_num, format_type = VCFTools.parse_filename_with_number(filename)
            if format_type == "prefix":
                info_parts.append(f"Format: nomor di awal ({file_start_num} {suffix}.vcf)")
            elif format_type == "middle":
                info_parts.append(f"Format: nomor di tengah ({prefix} {file_start_num} {suffix}.vcf)")
            else:
                info_parts.append(f"Format: nomor di akhir ({prefix} {file_start_num}.vcf)")
            
            info_text = f"\n{' | '.join(info_parts)}" if info_parts else ""
            
            await update.message.reply_text(
                f"✅ Berhasil membuat {len(vcf_files)} file VCF dengan {len(numbers)} kontak.{info_text}"
            )
            
            for filename, content in vcf_files:
                await update.message.reply_document(
                    document=io.BytesIO(content),
                    filename=filename
                )
            
            # Reset user data and files
            self.user_data[user_id] = {}
            if user_id in self.user_files:
                self.user_files[user_id] = []
            
        except ValueError as e:
            await update.message.reply_text(f"❌ Error pada parameter: {str(e)}")
        except Exception as e:
            await update.message.reply_text(f"❌ Error memproses parameter: {str(e)}")
            logger.error(f"Error processing VCF parameters: {str(e)}")


# Error handler function
async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle errors."""
    logger.error(f"Exception while handling an update: {context.error}")
    
    if update and update.effective_message:
        try:
            await update.effective_message.reply_text(
                "❌ Terjadi kesalahan. Silakan coba lagi atau ketik /start untuk memulai ulang."
            )
        except Exception:
            pass


async def main():
    """Main function to run the bot."""
    # Create bot instance
    bot = VCFTelegramBot()
    
    # Create application
    application = Application.builder().token(BOT_TOKEN).build()
    
    # Initialize the application
    await application.initialize()
    
    # Add handlers
    application.add_handler(CommandHandler("start", bot.start))
    application.add_handler(CallbackQueryHandler(bot.button_handler))
    
    # Separate message handlers
    application.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        bot.handle_message
    ))
    
    application.add_handler(MessageHandler(
        filters.Document.ALL,
        bot.handle_document
    ))
    
    # Add error handler
    application.add_error_handler(error_handler)
    
    print("🚀 VCF Tools Bot started!")
    print("Bot is running... Press Ctrl+C to stop.")
    
    # Run the bot
    await application.start()
    await application.updater.start_polling()
    
    # Keep the bot running
    try:
        await asyncio.Event().wait()
    except KeyboardInterrupt:
        print("\n✅ Bot stopped by user")
    finally:
        await application.stop()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n✅ Bot stopped by user")
    except Exception as e:
        print(f"❌ Fatal error: {e}")
        logger.error(f"Fatal error: {e}")