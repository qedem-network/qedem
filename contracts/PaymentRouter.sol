// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

/// @title PaymentRouter: website and agent checkout in the native coin
/// @notice The customer pays, and the router forwards the full amount to the
/// merchant in the same transaction and emits an event the merchant can check.
/// The router never holds money: it has no owner, no fee, no withdraw and no
/// upgrade. If the merchant cannot receive, the whole payment reverts and the
/// customer keeps the coins.
contract PaymentRouter {
    /// @dev A payment is identified by merchant, invoice and amount, so a
    /// stranger who pays a tiny amount against someone else's invoice cannot
    /// block the real payment.
    event Paid(address indexed merchant, bytes32 indexed invoiceId, address indexed payer, uint256 amount);
    event Refunded(address indexed merchant, bytes32 indexed invoiceId, address indexed to, uint256 amount);

    error ZeroMerchant();
    error ZeroAmount();
    error Expired();
    error AlreadyPaid();
    error ForwardFailed();

    /// keccak256(abi.encode(merchant, invoiceId, amount)) => paid
    mapping(bytes32 => bool) public paid;

    /// @param merchant   address that receives the coins
    /// @param invoiceId  32-byte invoice id chosen by the merchant (for example
    ///                   keccak256 of the order number)
    /// @param expiresAt  unix time after which the quote is no longer valid;
    ///                   0 means no expiry
    function pay(address merchant, bytes32 invoiceId, uint64 expiresAt) external payable {
        if (merchant == address(0)) revert ZeroMerchant();
        if (msg.value == 0) revert ZeroAmount();
        if (expiresAt != 0 && block.timestamp > expiresAt) revert Expired();
        bytes32 key = keccak256(abi.encode(merchant, invoiceId, msg.value));
        if (paid[key]) revert AlreadyPaid();
        paid[key] = true;
        (bool ok, ) = merchant.call{value: msg.value}("");
        if (!ok) revert ForwardFailed();
        emit Paid(merchant, invoiceId, msg.sender, msg.value);
    }

    /// @notice Lets a merchant send a refund that is linked to the invoice.
    function refund(bytes32 invoiceId, address payable to) external payable {
        if (msg.value == 0) revert ZeroAmount();
        (bool ok, ) = to.call{value: msg.value}("");
        if (!ok) revert ForwardFailed();
        emit Refunded(msg.sender, invoiceId, to, msg.value);
    }

    /// @notice True if this exact payment (merchant, invoice, amount) went through.
    function isPaid(address merchant, bytes32 invoiceId, uint256 amount) external view returns (bool) {
        return paid[keccak256(abi.encode(merchant, invoiceId, amount))];
    }
}
