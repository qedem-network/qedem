// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

/// Test only: an old-style token whose transfer functions return nothing (like USDT on Ethereum).
contract NoReturnToken {
    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;

    constructor(address to, uint256 amount) { balanceOf[to] = amount; }

    function approve(address spender, uint256 value) external { allowance[msg.sender][spender] = value; }

    function transferFrom(address from, address to, uint256 value) external {
        require(allowance[from][msg.sender] >= value && balanceOf[from] >= value, "no");
        allowance[from][msg.sender] -= value;
        balanceOf[from] -= value;
        balanceOf[to] += value;
    }
}
