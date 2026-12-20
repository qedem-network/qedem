// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

/// @title QuantumSafeWallet (version 2: offline guarantee)
/// @notice A wallet whose only owner is an ML-DSA-65 key (NIST FIPS 204,
///         post-quantum). There is no ECDSA owner, no admin and no recovery
///         key: funds move only with a valid post-quantum signature.
///
///         Version 2 adds an offline pocket, so a cheque signed with no network
///         cannot bounce because of something its payer does online:
///         - Pocket: coins the owner locks for offline cheques. Cheques draw only
///           on it, never on the wallet's nonce, so spending online, even
///           emptying the wallet, never touches them.
///         - Serials: each cheque has its own serial, used once, in any order.
///           Cheques to different people never get in each other's way.
///         - Expiry: every cheque dies at its expiry. Taking the pocket back
///           needs a close request and then `pocketDelay`, longer than any
///           cheque the official app signs lives, so every cheque signed before
///           the request can still be cashed.
///         - Bond: a second sum the owner locks. A cheque that cannot be paid
///           although its signature is valid is proof that the owner signed
///           something the official app never signs: two cheques on one serial,
///           more cheques than the pocket holds, or a cheque that outlives the
///           close request. Such a cheque freezes the pocket and the bond for
///           good and becomes a claim. After a claim window (`bondDelay`), if
///           all claims together fit in the bond, every one is paid in full and
///           the rest of the bond goes back to the wallet; if they do not fit,
///           nobody is paid from it and the whole bond stays locked here for
///           ever. So the owner can never win back his bond by flooding the
///           window with claims of his own, and cheating never pays him.
///         Without trusted hardware nothing can stop a tampered app from signing
///         twice; this contract makes sure an honest cheque always pays and a
///         dishonest one costs its signer the bond.
/// @dev Anyone may submit a transaction and pay its gas (a "relayer"); the
///      relayer has no power over the funds. Each signature covers the chain
///      id, this wallet's address and either a nonce and the exact call
///      (execute) or the whole cheque (cash), so it cannot be replayed,
///      redirected or reused on another chain or wallet.
contract QuantumSafeWallet {
    uint256 public constant VERSION = 2;
    /// ML-DSA-65 verification precompile of Ownership Network.
    address public constant MLDSA65_VERIFIER = address(0x0900);
    uint256 public constant PUBLIC_KEY_SIZE = 1952;
    uint256 public constant SIGNATURE_SIZE = 3309;
    /// Unchanged from version 1, so wallets sign execute() calls the same way.
    bytes32 public constant DOMAIN = keccak256("OwnershipNetwork.QuantumSafeWallet.v1");
    bytes32 public constant CHEQUE_DOMAIN = keccak256("Qedem.OfflineCheque.v2");

    // Pocket phases.
    uint8 public constant IDLE = 0;
    uint8 public constant OPEN = 1;
    uint8 public constant CLOSING = 2;
    // What cash() did with a cheque.
    uint8 public constant PAID = 1;
    uint8 public constant CLAIM_SAME_SERIAL = 2;
    uint8 public constant CLAIM_OVER_POCKET = 3;
    uint8 public constant CLAIM_LATE_EXPIRY = 4;
    // settled
    uint8 public constant CLAIMS_PAID = 1;
    uint8 public constant BOND_FORFEITED = 2;

    /// An offline cheque. The owner signs chequeDigest() of it with ML-DSA-65.
    struct Cheque {
        uint256 chainId;
        uint32 epoch;   // which pocket (each close-and-reopen starts a new one)
        uint64 serial;  // unique within the pocket; any order
        address to;
        uint128 amount;
        uint64 expiry;  // unix seconds; worthless after
    }

    struct Claim {
        address to;
        uint128 amount;
        bool paid;
    }

    struct PocketView {
        uint32 epoch;
        uint8 phase;
        uint8 settled;
        uint64 closeAt;
        uint64 frozenAt;
        bytes32 deviceTag;
        uint256 pocket;
        uint256 funded;
        uint256 bond;
        uint256 claimTotal;
        uint256 claims;
        uint256 spendable;
        uint64 maxExpiry;
        uint64 expiryGrace;
        uint64 pocketDelay;
        uint64 bondDelay;
    }

    /// keccak256 of the ML-DSA-65 public key that owns this wallet.
    bytes32 public publicKeyHash;
    /// Number of transactions executed; part of every signed execute() message.
    uint256 public nonce;

    /// Timing, fixed at creation (seconds). The official app signs cheques that
    /// expire at most maxExpiry after signing; expiryGrace covers clock error.
    uint64 public maxExpiry;
    uint64 public expiryGrace;
    /// Close request -> the pocket goes back to the wallet.
    uint64 public pocketDelay;
    /// Close request -> the bond goes back. After a freeze: the claim window.
    uint64 public bondDelay;

    uint32 public epoch;
    uint8 public phase;
    uint8 public settled;
    uint64 public closeAt;
    uint64 public frozenAt;
    /// Set by the app when it opens the pocket: only that install signs cheques
    /// on it, so a second phone restored from the same phrase cannot overspend it.
    bytes32 public deviceTag;

    uint128 public pocket;
    uint128 public funded;
    uint128 public bond;
    uint128 public claimsOwed;
    uint128 public forfeited;
    uint256 public claimTotal;

    /// Close time of every finished pocket.
    mapping(uint32 => uint64) public closedAt;
    /// keccak256(abi.encode(epoch, serial)) => digest of the cheque paid on it.
    mapping(bytes32 => bytes32) public cashed;
    /// Cheque digest => already a claim.
    mapping(bytes32 => bool) public claimed;
    Claim[] public claims;

    event Received(address indexed from, uint256 value);
    event Executed(uint256 indexed nonce, address indexed to, uint256 value, bytes32 dataHash);
    event KeyRotated(bytes32 oldKeyHash, bytes32 newKeyHash);
    event PocketFunded(uint32 indexed epoch, uint256 pocketAdded, uint256 bondAdded, bytes32 deviceTag);
    event CloseRequested(uint32 indexed epoch, uint256 at);
    event PocketReleased(uint32 indexed epoch, uint256 amount);
    event BondReleased(uint32 indexed epoch, uint256 amount);
    event Cashed(uint32 indexed epoch, uint64 indexed serial, address indexed to, uint256 amount, bytes32 digest);
    event Frozen(uint8 reason, bytes32 digest);
    event Claimed(uint256 indexed index, address indexed to, uint256 amount, uint8 reason, bytes32 digest);
    event Settled(bool paidInFull, uint256 claimTotal, uint256 bond);
    event ClaimPaid(uint256 indexed index, address indexed to, uint256 amount);

    constructor(bytes32 _publicKeyHash, uint64 _maxExpiry, uint64 _expiryGrace, uint64 _pocketDelay, uint64 _bondDelay) {
        require(_publicKeyHash != bytes32(0), "empty key");
        require(
            _maxExpiry > 0 && _pocketDelay > uint256(_maxExpiry) + _expiryGrace && _bondDelay >= _pocketDelay,
            "bad timing"
        );
        publicKeyHash = _publicKeyHash;
        maxExpiry = _maxExpiry;
        expiryGrace = _expiryGrace;
        pocketDelay = _pocketDelay;
        bondDelay = _bondDelay;
    }

    modifier onlySelf() {
        require(msg.sender == address(this), "only via execute");
        _;
    }

    receive() external payable {
        emit Received(msg.sender, msg.value);
    }

    /// What execute() may send: the balance minus everything locked.
    function spendable() public view returns (uint256) {
        uint256 held = uint256(pocket) + bond + claimsOwed + forfeited;
        uint256 b = address(this).balance;
        return b > held ? b - held : 0;
    }

    /// The 32-byte message the owner signs for a given call.
    function digest(address to, uint256 value, bytes calldata data, uint256 txNonce) public view returns (bytes32) {
        return keccak256(abi.encode(DOMAIN, block.chainid, address(this), txNonce, to, value, keccak256(data)));
    }

    /// The 32-byte message the owner signs for a cheque.
    function chequeDigest(Cheque calldata c) public view returns (bytes32) {
        return keccak256(abi.encode(CHEQUE_DOMAIN, c.chainId, address(this), c.epoch, c.serial, c.to, c.amount, c.expiry));
    }

    function _verify(bytes32 message, bytes calldata publicKey, bytes calldata signature) private view {
        require(publicKey.length == PUBLIC_KEY_SIZE && keccak256(publicKey) == publicKeyHash, "wrong key");
        require(signature.length == SIGNATURE_SIZE, "bad signature size");
        (bool ok, bytes memory out) = MLDSA65_VERIFIER.staticcall(abi.encodePacked(message, publicKey, signature));
        require(ok && out.length == 32 && abi.decode(out, (uint256)) == 1, "invalid post-quantum signature");
    }

    /// Execute a call signed by the post-quantum owner. It can spend only what
    /// is not locked in the pocket, the bond or claims.
    function execute(
        address to,
        uint256 value,
        bytes calldata data,
        bytes calldata publicKey,
        bytes calldata signature
    ) external returns (bytes memory result) {
        uint256 n = nonce;
        _verify(digest(to, value, data, n), publicKey, signature);
        require(value <= spendable(), "locked for offline cheques");

        nonce = n + 1; // before the call: blocks re-entrancy replays
        bool success;
        (success, result) = to.call{value: value}(data);
        require(success, "call failed");
        emit Executed(n, to, value, keccak256(data));
    }

    /// Replace the owner key. Only through execute(), and never while cheques
    /// signed with the current key may still be cashed or claimed.
    function rotateKey(bytes32 newPublicKeyHash) external onlySelf {
        require(newPublicKeyHash != bytes32(0), "empty key");
        require(frozenAt == 0 ? phase == IDLE : settled != 0, "pocket in use");
        emit KeyRotated(publicKeyHash, newPublicKeyHash);
        publicKeyHash = newPublicKeyHash;
    }

    // ── Offline pocket (owner, through execute) ──────────────────────────────

    /// Lock coins for offline cheques and/or the bond. The first call opens a
    /// new pocket (a new epoch) for the install `tag`; later calls top it up
    /// from the same install.
    function fundPocket(uint128 addPocket, uint128 addBond, bytes32 tag) external onlySelf {
        require(frozenAt == 0, "frozen");
        require(phase != CLOSING, "closing");
        require(uint256(addPocket) + addBond <= spendable(), "not enough");
        if (phase == IDLE) {
            require(addPocket > 0 && tag != bytes32(0), "empty pocket");
            epoch += 1;
            phase = OPEN;
            funded = 0;
            deviceTag = tag;
        } else {
            require(tag == deviceTag, "other device");
        }
        pocket += addPocket;
        funded += addPocket;
        bond += addBond;
        emit PocketFunded(epoch, addPocket, addBond, tag);
    }

    /// Start taking the pocket back. From now on the official app signs no
    /// cheque on it; cheques already signed stay payable until they expire.
    function requestClose() external onlySelf {
        require(frozenAt == 0, "frozen");
        require(phase == OPEN, "not open");
        phase = CLOSING;
        closeAt = uint64(block.timestamp);
        emit CloseRequested(epoch, block.timestamp);
    }

    /// After the delays, move the pocket and then the bond back to the wallet.
    /// Anyone may call it: the coins can only go back to the wallet.
    function release() external {
        require(frozenAt == 0, "frozen");
        require(phase == CLOSING, "not closing");
        bool did;
        if (pocket > 0 && block.timestamp >= uint256(closeAt) + pocketDelay) {
            emit PocketReleased(epoch, pocket);
            pocket = 0;
            did = true;
        }
        if (block.timestamp >= uint256(closeAt) + bondDelay) {
            emit BondReleased(epoch, bond);
            bond = 0;
            pocket = 0;
            closedAt[epoch] = closeAt;
            closeAt = 0;
            phase = IDLE;
            funded = 0;
            did = true;
        }
        require(did, "too early");
    }

    // ── Cheques (anyone may submit; the coins go only to the cheque's payee) ─

    /// Pay a cheque from the pocket, or, if a valid cheque cannot be paid,
    /// record the proof of fraud as a claim on the bond. Returns PAID or the
    /// CLAIM_* reason.
    function cash(Cheque calldata c, bytes calldata publicKey, bytes calldata signature) external returns (uint8) {
        require(c.chainId == block.chainid, "wrong chain");
        require(block.timestamp <= c.expiry, "expired");
        require(c.amount > 0 && c.to != address(0) && c.to != address(this), "bad cheque");
        require(c.epoch != 0 && c.epoch <= epoch, "no such pocket");
        bytes32 d = chequeDigest(c);
        _verify(d, publicKey, signature);
        require(!claimed[d], "already claimed");

        bytes32 slot = keccak256(abi.encode(c.epoch, c.serial));
        bytes32 prev = cashed[slot];
        require(prev != d, "already cashed");
        // Two different cheques signed on one serial.
        if (prev != bytes32(0)) return _claim(c, d, CLAIM_SAME_SERIAL);
        // A cheque that outlives its pocket's close request by more than the
        // app's longest expiry was signed after the request, or with a forbidden expiry.
        uint256 closed = closedAt[c.epoch];
        if (closed == 0 && c.epoch == epoch) closed = closeAt;
        if (closed != 0 && c.expiry > closed + maxExpiry + expiryGrace) return _claim(c, d, CLAIM_LATE_EXPIRY);
        require(c.epoch == epoch, "old pocket");
        // More signed than the pocket holds: cheques paid so far plus this one exceed what was locked.
        if (c.amount > pocket) return _claim(c, d, CLAIM_OVER_POCKET);

        cashed[slot] = d;
        pocket -= c.amount;
        emit Cashed(c.epoch, c.serial, c.to, c.amount, d);
        (bool ok, ) = c.to.call{value: c.amount}("");
        require(ok, "payment failed");
        return PAID;
    }

    function _claim(Cheque calldata c, bytes32 d, uint8 reason) private returns (uint8) {
        if (frozenAt == 0) {
            frozenAt = uint64(block.timestamp);
            emit Frozen(reason, d);
        }
        require(block.timestamp <= uint256(frozenAt) + bondDelay, "claims closed");
        claimed[d] = true;
        claims.push(Claim(c.to, c.amount, false));
        claimTotal += c.amount;
        emit Claimed(claims.length - 1, c.to, c.amount, reason, d);
        return reason;
    }

    /// After the claim window: pay all claims in full if they fit in the bond,
    /// otherwise lock the whole bond for ever. What is left of the pocket and of
    /// the bond after paying in full goes back to the wallet.
    function settle() external {
        require(frozenAt != 0 && settled == 0, "nothing to settle");
        require(block.timestamp > uint256(frozenAt) + bondDelay, "claims still open");
        bool full = claimTotal <= bond;
        emit Settled(full, claimTotal, bond);
        if (full) {
            settled = CLAIMS_PAID;
            claimsOwed = uint128(claimTotal);
        } else {
            settled = BOND_FORFEITED;
            forfeited += bond;
        }
        bond = 0;
        pocket = 0;
    }

    /// Pay one claim (anyone may call; it pays the claim's payee).
    function payClaim(uint256 i) external {
        require(settled == CLAIMS_PAID, "not payable");
        Claim storage cl = claims[i];
        require(!cl.paid, "already paid");
        cl.paid = true;
        claimsOwed -= cl.amount;
        emit ClaimPaid(i, cl.to, cl.amount);
        (bool ok, ) = cl.to.call{value: cl.amount}("");
        require(ok, "payment failed");
    }

    /// Everything an app needs about the pocket, in one call.
    function pocketState() external view returns (PocketView memory v) {
        v.epoch = epoch;
        v.phase = phase;
        v.settled = settled;
        v.closeAt = closeAt;
        v.frozenAt = frozenAt;
        v.deviceTag = deviceTag;
        v.pocket = pocket;
        v.funded = funded;
        v.bond = bond;
        v.claimTotal = claimTotal;
        v.claims = claims.length;
        v.spendable = spendable();
        v.maxExpiry = maxExpiry;
        v.expiryGrace = expiryGrace;
        v.pocketDelay = pocketDelay;
        v.bondDelay = bondDelay;
    }
}
