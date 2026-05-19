"""CLI entry point for mytools — quick file upload to LanZou / Mediy."""

from __future__ import annotations

import argparse
import sys


def cmd_lanzou(args):
    from .lanzou import LanzouClient

    client = LanzouClient()

    if args.action == "login":
        cookies = client.login(args.uid, args.pwd)
        print("Login OK. Cookie dict:")
        for k, v in cookies.items():
            print(f"  {k}={v}")

    elif args.action == "files":
        files = client.list_files(int(args.folder))
        for f in files:
            print(f"  [{f.id}] {f.name}  {f.size}  {f.time}  downs={f.downs}")

    elif args.action == "folders":
        folders = client.list_folders(int(args.folder))
        for f in folders:
            print(f"  [{f.id}] {f.name}  desc={f.description}")

    elif args.action == "upload":
        url = client.upload_file(args.file, int(args.folder))
        print(f"Upload OK: {url}")

    elif args.action == "download":
        url = client.get_download_url(args.url, args.password or "")
        print(f"Direct URL: {url}")

    elif args.action == "share":
        info = client.get_file_share_info(int(args.file_id))
        print(f"Share URL: {info.url}")
        if info.has_password:
            print(f"Password: {info.password}")

    elif args.action == "mkdir":
        ok = client.mkdir(int(args.parent), args.name, args.desc or "")
        print("OK" if ok else "FAILED")

    elif args.action == "delete":
        ok = client.delete_file(int(args.file_id))
        print("OK" if ok else "FAILED")

    else:
        print(f"Unknown action: {args.action}")


def cmd_mediy(args):
    from .mediup import MediyClient

    client = MediyClient()

    if args.action == "upload":
        result = client.upload(args.file)
        print(f"Upload OK: {result.url}")
        print(f"  filename: {result.filename}")
        print(f"  size: {result.size}")

    elif args.action == "download":
        path = client.download(args.filename, args.output or "")
        print(f"Downloaded: {path}")

    elif args.action == "url":
        url = client.download_url(args.filename)
        print(f"Download URL: {url}")

    else:
        print(f"Unknown action: {args.action}")


def main():
    parser = argparse.ArgumentParser(prog="mytools", description="Red team file toolkit")
    sub = parser.add_subparsers(dest="service")

    # -- lanzou --
    lz = sub.add_parser("lanzou", help="LanZou Cloud operations")
    lz.add_argument("action", choices=[
        "login", "files", "folders", "upload", "download",
        "share", "mkdir", "delete",
    ])
    lz.add_argument("--uid", default="")
    lz.add_argument("--pwd", default="")
    lz.add_argument("--folder", default="-1")
    lz.add_argument("--file", default="")
    lz.add_argument("--file-id", default="0")
    lz.add_argument("--url", default="")
    lz.add_argument("--password", default="")
    lz.add_argument("--parent", default="-1")
    lz.add_argument("--name", default="")
    lz.add_argument("--desc", default="")
    lz.add_argument("--output", default="")

    # -- mediy --
    md = sub.add_parser("mediy", help="Mediy quick upload")
    md.add_argument("action", choices=["upload", "download", "url"])
    md.add_argument("--file", default="")
    md.add_argument("--filename", default="")
    md.add_argument("--output", default="")

    args = parser.parse_args()
    if args.service == "lanzou":
        cmd_lanzou(args)
    elif args.service == "mediy":
        cmd_mediy(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
