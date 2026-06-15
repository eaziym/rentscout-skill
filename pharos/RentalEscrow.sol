// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// @title RentalEscrow — minimal deposit escrow for the RentScout settlement skill.
/// @notice Hackathon stub (Pharos). A tenant escrows a rental deposit against a
///         listing id discovered by the RentScout search skill; the landlord
///         claims it once both sides confirm move-in, or the tenant reclaims it
///         after a timeout if the landlord never confirms.
/// @dev    Intentionally tiny and audit-friendly: no admin, no upgradeability,
///         no external calls except the final value transfer. Not production.
contract RentalEscrow {
    enum State { None, Funded, Released, Refunded }

    struct Deal {
        address tenant;
        address landlord;
        uint256 amount;
        uint64  fundedAt;
        State   state;
    }

    uint64 public constant REFUND_TIMEOUT = 14 days;

    // listingId (keccak256 of the off-chain post id) => deal
    mapping(bytes32 => Deal) public deals;

    event Deposited(bytes32 indexed listingId, address indexed tenant, address indexed landlord, uint256 amount);
    event Released(bytes32 indexed listingId, address indexed landlord, uint256 amount);
    event Refunded(bytes32 indexed listingId, address indexed tenant, uint256 amount);

    /// @notice Tenant escrows `msg.value` for `listingId`, payable to `landlord`.
    function deposit(bytes32 listingId, address landlord) external payable {
        require(msg.value > 0, "no value");
        require(landlord != address(0), "bad landlord");
        Deal storage d = deals[listingId];
        require(d.state == State.None, "exists");
        deals[listingId] = Deal(msg.sender, landlord, msg.value, uint64(block.timestamp), State.Funded);
        emit Deposited(listingId, msg.sender, landlord, msg.value);
    }

    /// @notice Tenant confirms move-in; deposit is released to the landlord.
    function release(bytes32 listingId) external {
        Deal storage d = deals[listingId];
        require(d.state == State.Funded, "not funded");
        require(msg.sender == d.tenant, "only tenant");
        d.state = State.Released;
        uint256 amt = d.amount;
        emit Released(listingId, d.landlord, amt);
        (bool ok, ) = d.landlord.call{value: amt}("");
        require(ok, "transfer failed");
    }

    /// @notice After the timeout, the tenant can reclaim an unreleased deposit.
    function refund(bytes32 listingId) external {
        Deal storage d = deals[listingId];
        require(d.state == State.Funded, "not funded");
        require(msg.sender == d.tenant, "only tenant");
        require(block.timestamp >= d.fundedAt + REFUND_TIMEOUT, "too early");
        d.state = State.Refunded;
        uint256 amt = d.amount;
        emit Refunded(listingId, d.tenant, amt);
        (bool ok, ) = d.tenant.call{value: amt}("");
        require(ok, "transfer failed");
    }
}
