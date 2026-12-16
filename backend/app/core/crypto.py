from cryptography.fernet import Fernet


def get_cipher(encryption_key: str) -> Fernet:
    return Fernet(encryption_key.encode())


def encrypt(cipher: Fernet, plaintext: str) -> str:
    return cipher.encrypt(plaintext.encode()).decode()


def decrypt(cipher: Fernet, ciphertext: str) -> str:
    return cipher.decrypt(ciphertext.encode()).decode()
