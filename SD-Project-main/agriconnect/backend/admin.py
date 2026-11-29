"""Create an Admin account for AgriConnect. Run: python3 admin.py"""
import getpass
import re
import db

def main():
    db.init_db()
    name = input("Admin name: ").strip()
    phone = re.sub(r"\s+", "", input("Admin phone (10 digits): ").strip())
    password = getpass.getpass("Admin password (min 6 chars): ")

    if not name or not re.fullmatch(r"\+?\d{10,13}", phone) or len(password) < 6:
        print("Error: Provide a valid name, 10-digit phone, and 6+ char password.")
        return
    if db.phone_exists(phone):
        print("Error: That phone number is already registered.")
        return

    uid = db.register_user(name, phone, password, "Admin", "", is_verified=1, verification_status="approved")
    print(f"Admin account created (id={uid}). Log in at /login with phone {phone}.")

if __name__ == "__main__":
    main()