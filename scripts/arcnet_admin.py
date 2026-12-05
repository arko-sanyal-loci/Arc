#!/usr/bin/env python3
"""Local operator provisioning; never receives OAuth tokens or secrets as CLI args."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.arcnet_server import load_control
from core.arcnet_control import Identity


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command',required=True)
    bind=commands.add_parser('bind-identity')
    bind.add_argument('--issuer',choices=('https://accounts.google.com','arcnet://workloads'),required=True)
    bind.add_argument('--subject',required=True,help='independently verified provider subject; never a token')
    bind.add_argument('--principal',choices=('arko','arc'),required=True)
    bind.add_argument('--role',choices=('administrator','arc_director','arc_service'),required=True)
    args=parser.parse_args()
    if args.role=='administrator' and (args.principal!='arko' or args.issuer!='https://accounts.google.com'):
        parser.error('this initial owner profile reserves human administration for the verified Arko identity')
    if args.role=='arc_service' and (args.principal!='arc' or args.issuer!='arcnet://workloads'):
        parser.error('Arc service role requires a separately provisioned workload identity')
    if args.role=='arc_director' and (args.principal!='arc' or args.issuer!='https://accounts.google.com'):
        parser.error('Arc director browser identity must be explicitly provisioned')
    control=load_control()
    try:
        control.provision_identity(Identity(args.issuer,args.subject),args.principal,args.role)
        print('Verified-identity binding saved locally. No provider token, mailbox password or private memory was read.')
    finally:control.close()


if __name__=='__main__':main()
