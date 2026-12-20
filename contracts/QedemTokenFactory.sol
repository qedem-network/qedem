// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

import "./QedemToken.sol";

/// @title QedemTokenFactory
/// @notice What the "Create a token" page calls on mainnet: it deploys a
///         QedemToken for the caller and charges one fixed creation fee.
///         The fee and the address that receives it are set once, when the
///         factory is deployed, and can never change. There is no owner, no
///         admin and no withdraw: the fee goes straight to `feeRecipient` in
///         the same transaction, and the factory never holds money.
///         To change the fee, a new factory is deployed and the page points
///         to it; tokens made by an old factory are not affected.
/// @dev The tokens themselves stay exactly as before: no owner, no minting,
///      no transfer tax. A fee of 0 makes creation free (testnet).
///      Anyone can still deploy QedemToken directly and skip the factory;
///      the fee pays for the convenience of the page, not for permission.
///      The factory refuses the symbols of well-known coins (QDM, USDC, USDT,
///      ETH, BTC...), in any letter case, so the official page can never be
///      used to make a fake stablecoin or a fake QDM. The chain itself stays
///      neutral: this is a rule of this one factory, not of the network.
contract QedemTokenFactory {
    uint256 public immutable fee;
    address public immutable feeRecipient;

    event TokenCreated(address indexed token, address indexed creator, string name, string symbol, uint256 supply);

    error WrongFee(uint256 sent, uint256 required);
    error FeeTransferFailed();
    error ReservedSymbol();

    constructor(uint256 fee_, address feeRecipient_) {
        require(fee_ == 0 || feeRecipient_ != address(0), "fee needs a recipient");
        fee = fee_;
        feeRecipient = feeRecipient_;
    }

    /// @notice Creates a token and sends its whole supply to `recipient`
    ///         (the page uses the caller, or a QuantumSafeWallet the caller chose).
    /// @param supply Whole supply in base units (18 decimals).
    function create(string calldata name_, string calldata symbol_, uint256 supply, address recipient)
        external
        payable
        returns (address token)
    {
        if (msg.value != fee) revert WrongFee(msg.value, fee);
        if (isReserved(symbol_)) revert ReservedSymbol();
        token = address(new QedemToken(name_, symbol_, supply, recipient));
        emit TokenCreated(token, msg.sender, name_, symbol_, supply);
        if (msg.value > 0) {
            (bool ok,) = feeRecipient.call{value: msg.value}("");
            if (!ok) revert FeeTransferFailed();
        }
    }

    /// @notice True if `symbol_` (any letter case) is the symbol of a well-known coin.
    function isReserved(string calldata symbol_) public pure returns (bool) {
        bytes memory b = bytes(symbol_);
        if (b.length > 11) return false; // QedemToken refuses these anyway
        for (uint256 i; i < b.length; ++i) {
            if (b[i] >= 0x61 && b[i] <= 0x7a) b[i] = bytes1(uint8(b[i]) - 32);
        }
        bytes32 h = keccak256(b);
        return h == keccak256("QDM") || h == keccak256("WQDM") || h == keccak256("QEDEM")
            || h == keccak256("USDC") || h == keccak256("USDT") || h == keccak256("DAI") || h == keccak256("USDE")
            || h == keccak256("PYUSD") || h == keccak256("EURC") || h == keccak256("ETH") || h == keccak256("WETH")
            || h == keccak256("BTC") || h == keccak256("WBTC") || h == keccak256("SOL") || h == keccak256("BNB")
            || h == keccak256("ATOM") || h == keccak256("XRP");
    }
}
