import os
import smtplib
from dotenv import load_dotenv

load_dotenv()

host = os.getenv("MAIL_SERVER")
port = int(os.getenv("MAIL_PORT", 587))
username = os.getenv("MAIL_USERNAME")
password = os.getenv("MAIL_PASSWORD")

print("Host:", host)
print("Port:", port)
print("Username loaded:", bool(username))
print("Password loaded:", bool(password))

try:
    with smtplib.SMTP(host, port, timeout=20) as smtp:
        smtp.ehlo()
        smtp.starttls()
        smtp.ehlo()
        smtp.login(username, password)

    print("SMTP authentication successful!")

except smtplib.SMTPAuthenticationError:
    print("SMTP authentication failed. Check your Brevo SMTP credentials.")

except Exception as e:
    print("SMTP error:", str(e))