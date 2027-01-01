#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The repository registry: which repositories, how deep, and the group each one is counted under.

    repos.py        # print the number of repositories by depth and by group

tier 'deep' = issues, pull requests, every comment, reviews, releases, stars, commits by file
tier 'wide' = issue and pull request metadata, releases, stars, commits by file (no comment bodies, no reviews)
tier 'ref'  = git history only, never counted: an upstream that a registered fork inherits from
fork_of     = the upstream whose history the repository carries (commits already in the upstream are not counted twice)
To add a repository: one row here, then run harvest_git.py and harvest_github.py again (both resume).

Standard library only.
"""

DEEP, WIDE, REF = "deep", "wide", "ref"

REGISTRY = [
    # (owner/name, tier, group, fork_of)
    ("bitcoin/bitcoin", DEEP, "Bitcoin Core", None),
    ("bitcoin/bips", DEEP, "Specifications", None),
    ("bitcoin-core/secp256k1", DEEP, "Core Libraries", None),
    ("bitcoin-core/gui", DEEP, "Bitcoin Core", "bitcoin/bitcoin"),
    ("bitcoin-core/gui-qml", DEEP, "Bitcoin Core", None),
    ("bitcoin-core/libmultiprocess", DEEP, "Core Libraries", None),
    ("bitcoin-core/minisketch", DEEP, "Core Libraries", None),
    ("bitcoin-core/ctaes", DEEP, "Core Libraries", None),
    ("bitcoin-core/leveldb-subtree", DEEP, "Core Libraries", "google/leveldb"),
    ("bitcoin-core/crc32c-subtree", DEEP, "Core Libraries", "google/crc32c"),
    ("bitcoin-core/univalue-subtree", DEEP, "Core Libraries", "jgarzik/univalue"),
    ("bitcoin-core/HWI", DEEP, "Core Tooling", None),
    ("bitcoin-core/btcdeb", DEEP, "Core Tooling", None),
    ("bitcoin-core/qa-assets", DEEP, "Core Tooling", None),
    ("bitcoin-core/bitcoin-maintainer-tools", DEEP, "Core Tooling", None),
    ("bitcoin-core/packaging", DEEP, "Core Tooling", None),
    ("bitcoin-core/asmap-data", DEEP, "Core Tooling", None),
    ("bitcoin-core/guix.sigs", DEEP, "Release Attestations", None),
    ("bitcoin-core/gitian.sigs", DEEP, "Release Attestations", None),
    ("bitcoin-core/bitcoin-detached-sigs", DEEP, "Release Attestations", None),
    ("bitcoin-core/bitcoincore.org", DEEP, "Websites and Docs", None),
    ("bitcoin-core/meta", DEEP, "Websites and Docs", None),
    ("bitcoin-core/bitcoin-devwiki", DEEP, "Websites and Docs", None),
    ("bitcoin-core/docs", DEEP, "Websites and Docs", None),
    ("bitcoin-dot-org/Bitcoin.org", DEEP, "Websites and Docs", None),
    ("bitcoinops/bitcoinops.github.io", DEEP, "Websites and Docs", None),
    ("bitcoin-core-review-club/website", DEEP, "Websites and Docs", None),
    ("bitcoinknots/bitcoin", DEEP, "Core Derivatives", "bitcoin/bitcoin"),
    ("bitcoin-inquisition/bitcoin", DEEP, "Core Derivatives", "bitcoin/bitcoin"),
    ("bitcoin-inquisition/binana", DEEP, "Specifications", None),
    # other node implementations
    ("btcsuite/btcd", WIDE, "Other Node Implementations", None),
    ("libbitcoin/libbitcoin-system", WIDE, "Other Node Implementations", None),
    ("libbitcoin/libbitcoin-node", WIDE, "Other Node Implementations", None),
    ("bcoin-org/bcoin", WIDE, "Other Node Implementations", None),
    ("getfloresta/Floresta", WIDE, "Other Node Implementations", None),
    ("utreexo/utreexod", WIDE, "Other Node Implementations", "btcsuite/btcd"),
    ("bitcoin-s/bitcoin-s", WIDE, "Other Node Implementations", None),
    # libraries
    ("rust-bitcoin/rust-bitcoin", WIDE, "Libraries", None),
    ("rust-bitcoin/rust-secp256k1", WIDE, "Libraries", None),
    ("rust-bitcoin/rust-miniscript", WIDE, "Libraries", None),
    ("bitcoindevkit/bdk", WIDE, "Libraries", None),
    ("bitcoinj/bitcoinj", WIDE, "Libraries", None),
    ("bitcoinjs/bitcoinjs-lib", WIDE, "Libraries", None),
    ("MetacoSA/NBitcoin", WIDE, "Libraries", None),
    ("petertodd/python-bitcoinlib", WIDE, "Libraries", None),
    ("BlockstreamResearch/secp256k1-zkp", WIDE, "Libraries", "bitcoin-core/secp256k1"),
    ("sipa/miniscript", WIDE, "Libraries", None),
    ("ElementsProject/libwally-core", WIDE, "Libraries", None),
    ("payjoin/rust-payjoin", WIDE, "Libraries", None),
    ("bitcoin/libbase58", WIDE, "Libraries", "luke-jr/libbase58"),
    ("bitcoin/libblkmaker", WIDE, "Mining", None),
    # Lightning
    ("lightning/bolts", WIDE, "Lightning", None),
    ("lightning/blips", WIDE, "Lightning", None),
    ("lightningnetwork/lnd", WIDE, "Lightning", None),
    ("ElementsProject/lightning", WIDE, "Lightning", None),
    ("ACINQ/eclair", WIDE, "Lightning", None),
    ("lightningdevkit/rust-lightning", WIDE, "Lightning", None),
    ("lightninglabs/neutrino", WIDE, "Lightning", None),
    ("lightninglabs/taproot-assets", WIDE, "Lightning", None),
    ("lnbits/lnbits", WIDE, "Lightning", None),
    # sidechains and second layers
    ("ElementsProject/elements", WIDE, "Sidechains and Layer 2", "bitcoin/bitcoin"),
    ("fedimint/fedimint", WIDE, "Sidechains and Layer 2", None),
    ("cashubtc/nuts", WIDE, "Sidechains and Layer 2", None),
    ("cashubtc/nutshell", WIDE, "Sidechains and Layer 2", None),
    ("BitVM/BitVM", WIDE, "Sidechains and Layer 2", None),
    ("arkade-os/arkd", WIDE, "Sidechains and Layer 2", None),
    ("rsksmart/rskj", WIDE, "Sidechains and Layer 2", None),
    # servers, explorers, node distributions
    ("romanz/electrs", WIDE, "Servers and Infrastructure", None),
    ("cculianu/Fulcrum", WIDE, "Servers and Infrastructure", None),
    ("spesmilo/electrumx", WIDE, "Servers and Infrastructure", "kyuupichan/electrumx"),
    ("kyuupichan/electrumx", WIDE, "Servers and Infrastructure", None),
    ("Blockstream/esplora", WIDE, "Servers and Infrastructure", None),
    ("mempool/mempool", WIDE, "Servers and Infrastructure", None),
    ("btcpayserver/btcpayserver", WIDE, "Servers and Infrastructure", None),
    ("getumbrel/umbrel", WIDE, "Servers and Infrastructure", None),
    ("Start9Labs/start-technologies", WIDE, "Servers and Infrastructure", None),
    ("raspiblitz/raspiblitz", WIDE, "Servers and Infrastructure", None),
    ("bitcoin-dev-project/warnet", WIDE, "Servers and Infrastructure", None),
    # wallets and signing devices
    ("spesmilo/electrum", WIDE, "Wallets and Signers", None),
    ("sparrowwallet/sparrow", WIDE, "Wallets and Signers", None),
    ("WalletWasabi/WalletWasabi", WIDE, "Wallets and Signers", None),
    ("JoinMarket-Org/joinmarket-clientserver", WIDE, "Wallets and Signers", None),
    ("BlueWallet/BlueWallet", WIDE, "Wallets and Signers", None),
    ("wizardsardine/liana", WIDE, "Wallets and Signers", None),
    ("cryptoadvance/specter-desktop", WIDE, "Wallets and Signers", None),
    ("btcsuite/btcwallet", WIDE, "Wallets and Signers", None),
    ("bisq-network/bisq", WIDE, "Other", None),
    ("trezor/trezor-firmware", WIDE, "Wallets and Signers", None),
    ("Coldcard/firmware", WIDE, "Wallets and Signers", None),
    ("BitBoxSwiss/bitbox02-firmware", WIDE, "Wallets and Signers", None),
    ("LedgerHQ/app-bitcoin", WIDE, "Wallets and Signers", None),
    # mining
    ("stratum-mining/stratum", WIDE, "Mining", None),
    ("OCEAN-xyz/datum_gateway", WIDE, "Mining", None),
    ("ckolivas/cgminer", WIDE, "Mining", "jgarzik/cpuminer"),
    ("luke-jr/bfgminer", WIDE, "Mining", None),
    ("bitaxeorg/ESP-Miner", WIDE, "Mining", None),
    # other
    ("ordinals/ord", WIDE, "Other", None),
    ("bitcoinbook/bitcoinbook", WIDE, "Websites and Docs", None),
    # upstreams that are not counted, mirrored only so that a fork's inherited commits can be told from its own
    ("google/leveldb", REF, "Reference", None),
    ("google/crc32c", REF, "Reference", None),
    ("jgarzik/univalue", REF, "Reference", None),
    ("luke-jr/libbase58", REF, "Reference", None),
    ("jgarzik/cpuminer", REF, "Reference", None),
]

assert len({r[0].lower() for r in REGISTRY}) == len(REGISTRY), "duplicate repo"


def slug(full):
    return full.replace("/", "__")


def repos(tier=None):
    return [r for r in REGISTRY if tier in (None, r[1])]


if __name__ == "__main__":
    from collections import Counter
    print(len(REGISTRY), "repos;", dict(Counter(r[1] for r in REGISTRY)))
    for g, n in Counter(r[2] for r in REGISTRY).most_common():
        print(f"  {n:3}  {g}")
