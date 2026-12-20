// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

interface IERC20Min {
    function balanceOf(address) external view returns (uint256);
}

/// @title PaymentRouterV2: checkout in the native coin or any ERC-20 token, with merchant cashback
/// @notice What is new compared with PaymentRouter (v1):
///   - pay in the native coin (payNative) or in any ERC-20 token (payToken), for example a stablecoin;
///   - cashback: each merchant sets its own rate (0 to 25%). The customer gets it back in the same
///     transaction and in the same coin or token, so it is paid out of the merchant's own takings.
///     Nothing is minted and nobody else pays for it;
///   - refunds in the native coin or a token, linked to the invoice.
/// Like v1, the router never holds money between transactions. It has no owner, no fee, no pause,
/// no block-list, no withdraw and no upgrade. A merchant controls only its own cashback rate.
contract PaymentRouterV2 {
    /// Highest cashback a merchant can set: 25% (protects against typing 10000 for 100%).
    uint16 public constant MAX_CASHBACK_BPS = 2500;
    address public constant NATIVE = address(0);

    /// merchant => cashback in basis points (100 = 1%)
    mapping(address => uint16) public cashbackBps;
    /// keccak256(abi.encode(merchant, invoiceId, token, amount)) => paid
    mapping(bytes32 => bool) public paid;

    event CashbackSet(address indexed merchant, uint16 bps);
    /// amount is the full invoice amount; the merchant received amount - cashback and the payer got
    /// cashback back. token is address(0) for the native coin.
    event Paid(address indexed merchant, bytes32 indexed invoiceId, address indexed payer, address token,
               uint256 amount, uint256 cashback);
    event Refunded(address indexed merchant, bytes32 indexed invoiceId, address indexed to, address token, uint256 amount);

    error ZeroMerchant();
    error ZeroAmount();
    error Expired();
    error AlreadyPaid();
    error CashbackTooHigh();
    error CashbackBelowQuote();
    error TransferFailed();
    error TokenTookAFee();
    error NotAToken();
    error WrongValue();

    /// @notice A merchant sets its own cashback rate. Takes effect for the next payment.
    function setCashback(uint16 bps) external {
        if (bps > MAX_CASHBACK_BPS) revert CashbackTooHigh();
        cashbackBps[msg.sender] = bps;
        emit CashbackSet(msg.sender, bps);
    }

    /// @notice What the merchant receives and what the payer gets back for an invoice of `amount`.
    function quote(address merchant, uint256 amount) public view returns (uint256 toMerchant, uint256 cashback) {
        cashback = (amount * cashbackBps[merchant]) / 10_000;
        toMerchant = amount - cashback;
    }

    /// @notice Pay an invoice in the native coin. Send exactly the invoice amount; the cashback
    /// comes back to the sender in the same transaction.
    /// @param minCashbackBps the rate the wallet showed the customer; the payment fails if the
    ///        merchant lowered it in the meantime (0 = no cashback expected)
    function payNative(address merchant, bytes32 invoiceId, uint64 expiresAt, uint16 minCashbackBps) external payable {
        (uint256 toMerchant, uint256 cashback) = _record(merchant, invoiceId, NATIVE, msg.value, expiresAt, minCashbackBps);
        _sendNative(merchant, toMerchant);
        if (cashback != 0) _sendNative(msg.sender, cashback);
        emit Paid(merchant, invoiceId, msg.sender, NATIVE, msg.value, cashback);
    }

    /// @notice Pay an invoice in an ERC-20 token. First approve this router for `amount` (or the
    /// net amount from quote). The router moves only the merchant's share; the cashback simply stays
    /// with the payer. Tokens that take a fee on transfer are refused, so the merchant always gets
    /// exactly what the event says.
    function payToken(address token, address merchant, bytes32 invoiceId, uint256 amount, uint64 expiresAt,
                      uint16 minCashbackBps) external {
        if (token.code.length == 0) revert NotAToken();
        (uint256 toMerchant, uint256 cashback) = _record(merchant, invoiceId, token, amount, expiresAt, minCashbackBps);
        if (toMerchant != 0) {
            uint256 before = IERC20Min(token).balanceOf(merchant);
            _transferFrom(token, msg.sender, merchant, toMerchant);
            if (IERC20Min(token).balanceOf(merchant) - before != toMerchant) revert TokenTookAFee();
        }
        emit Paid(merchant, invoiceId, msg.sender, token, amount, cashback);
    }

    /// @notice A merchant sends a refund linked to an invoice (native coin: send it as value; token:
    /// approve this router first). Tip: refund amount - cashback, since the customer kept the cashback.
    function refund(address token, bytes32 invoiceId, address to, uint256 amount) external payable {
        if (amount == 0) revert ZeroAmount();
        if (token == NATIVE) {
            if (msg.value != amount) revert WrongValue();
            _sendNative(to, amount);
        } else {
            if (msg.value != 0) revert WrongValue();
            if (token.code.length == 0) revert NotAToken();
            _transferFrom(token, msg.sender, to, amount);
        }
        emit Refunded(msg.sender, invoiceId, to, token, amount);
    }

    /// @notice True if this exact payment (merchant, invoice, token, amount) went through.
    function isPaid(address merchant, bytes32 invoiceId, address token, uint256 amount) external view returns (bool) {
        return paid[keccak256(abi.encode(merchant, invoiceId, token, amount))];
    }

    function _record(address merchant, bytes32 invoiceId, address token, uint256 amount, uint64 expiresAt,
                     uint16 minCashbackBps) private returns (uint256 toMerchant, uint256 cashback) {
        if (merchant == address(0)) revert ZeroMerchant();
        if (amount == 0) revert ZeroAmount();
        if (expiresAt != 0 && block.timestamp > expiresAt) revert Expired();
        if (cashbackBps[merchant] < minCashbackBps) revert CashbackBelowQuote();
        // The key includes the amount and token, so a stranger who pays a tiny amount (or in another
        // token) against someone else's invoice cannot block the real payment.
        bytes32 key = keccak256(abi.encode(merchant, invoiceId, token, amount));
        if (paid[key]) revert AlreadyPaid();
        paid[key] = true; // effects before any external call
        (toMerchant, cashback) = quote(merchant, amount);
    }

    function _sendNative(address to, uint256 value) private {
        (bool ok, ) = to.call{value: value}("");
        if (!ok) revert TransferFailed();
    }

    /// Works with tokens that return true, and with older tokens that return nothing.
    function _transferFrom(address token, address from, address to, uint256 value) private {
        (bool ok, bytes memory ret) = token.call(abi.encodeWithSelector(0x23b872dd, from, to, value));
        if (!ok || (ret.length != 0 && !abi.decode(ret, (bool)))) revert TransferFailed();
    }
}
