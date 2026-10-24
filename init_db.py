"""
Script pembantu inisialisasi basis data MariaDB/MySQL SADEWA BP3 Curug.
"""
import sys
import os
import pymysql

pymysql.install_as_MySQLdb()


def init_database(host='127.0.0.1', port=3306, user='root', password=''):
    print(f"Mencoba menghubungkan ke MariaDB/MySQL di {host}:{port} sebagai user '{user}'...")
    try:
        conn = pymysql.connect(
            host=host,
            port=int(port),
            user=user,
            password=password,
            charset='utf8mb4'
        )
        cursor = conn.cursor()
        print("Koneksi berhasil! Membuat basis data 'sadewa_db'...")
        cursor.execute("CREATE DATABASE IF NOT EXISTS sadewa_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;")
        print("Basis data 'sadewa_db' siap!")
        cursor.close()
        conn.close()
        return True
    except Exception as e:
        print(f"Gagal menghubungkan ke database: {e}")
        return False


if __name__ == '__main__':
    host = sys.argv[1] if len(sys.argv) > 1 else '127.0.0.1'
    port = sys.argv[2] if len(sys.argv) > 2 else '3306'
    user = sys.argv[3] if len(sys.argv) > 3 else 'root'
    password = sys.argv[4] if len(sys.argv) > 4 else ''

    success = init_database(host, port, user, password)
    sys.exit(0 if success else 1)
