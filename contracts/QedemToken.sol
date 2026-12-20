// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

/// @title QedemToken
/// @notice The ERC-20 that the Qedem "Create a token" page deploys.
///         The whole supply is created once, at deployment, and sent to one
///         address. There is no owner, no admin, no minting, no pause and no
///         blacklist: after deployment nobody, the creator included, can
///         change the token, create more of it, or move anyone's balance.
///         That matches the Qedem constitution (no freezing, no seizing) and
///         leaves no admin key for an attacker, quantum or not, to steal.
/// @dev The recipient may be a QuantumSafeWallet: its balance can then only
///      move with an ML-DSA-65 (post-quantum) signature.
contract QedemToken {
    string public name;
    string public symbol;
    uint8 public constant decimals = 18;
    uint256 public immutable totalSupply;

    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);

    constructor(string memory name_, string memory symbol_, uint256 supply, address recipient) {
        uint256 n = bytes(name_).length;
        uint256 s = bytes(symbol_).length;
        require(n > 0 && n <= 64, "name: 1 to 64 bytes");
        require(s > 0 && s <= 11, "symbol: 1 to 11 bytes");
        require(supply > 0, "supply: must be above zero");
        require(recipient != address(0), "recipient: zero address");
        name = name_;
        symbol = symbol_;
        totalSupply = supply;
        balanceOf[recipient] = supply;
        emit Transfer(address(0), recipient, supply);
    }

    function transfer(address to, uint256 value) external returns (bool) {
        _transfer(msg.sender, to, value);
        return true;
    }

    function approve(address spender, uint256 value) external returns (bool) {
        allowance[msg.sender][spender] = value;
        emit Approval(msg.sender, spender, value);
        return true;
    }

    function transferFrom(address from, address to, uint256 value) external returns (bool) {
        uint256 allowed = allowance[from][msg.sender];
        if (allowed != type(uint256).max) {
            require(allowed >= value, "allowance too low");
            unchecked {
                allowance[from][msg.sender] = allowed - value;
            }
        }
        _transfer(from, to, value);
        return true;
    }

    function _transfer(address from, address to, uint256 value) private {
        require(to != address(0), "transfer to zero address");
        uint256 balance = balanceOf[from];
        require(balance >= value, "balance too low");
        unchecked {
            // Cannot overflow: the sum of all balances is totalSupply.
            balanceOf[from] = balance - value;
            balanceOf[to] += value;
        }
        emit Transfer(from, to, value);
    }
}
