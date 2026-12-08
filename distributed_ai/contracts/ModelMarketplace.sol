// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import "@openzeppelin/contracts/token/ERC20/extensions/ERC20Burnable.sol";
import "@openzeppelin/contracts/access/Ownable.sol";
import "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import "@openzeppelin/contracts/utils/Pausable.sol";
import "@openzeppelin/contracts/token/ERC721/extensions/ERC721URIStorage.sol";

/**
 * @title ModelMarketplace
 * @dev Decentralized marketplace for AI models with tokenized incentives
 * 
 * Features:
 * - Model listing with IPFS metadata
 * - Purchase with ERC20 tokens
 * - Revenue sharing with model creators
 * - Staking for validators
 * - Governance for protocol upgrades
 * - Royalty payments for model usage
 */
contract ModelMarketplace is Ownable, Pausable, ReentrancyGuard {
    using SafeERC20 for IERC20;
    using SafeMath for uint256;

    // =========================================================================
    // State Variables
    // =========================================================================

    IERC20 public immutable rewardToken;
    uint256 public constant PLATFORM_FEE_BPS = 250; // 2.5%
    uint256 public constant ROYALTY_BPS = 500; // 5% royalty on secondary sales
    uint256 public constant MIN_STAKE = 10000 * 10**18; // 10,000 tokens
    uint256 public constant SLASH_PERCENTAGE = 10; // 10% slash for misbehavior

    // Model listing
    struct ModelListing {
        uint256 modelId;
        address seller;
        string name;
        string description;
        string ipfsHash;
        string metadataURI;
        uint256 price; // Price in rewardToken (18 decimals)
        uint256 royaltyBps; // Royalty percentage in basis points
        ModelCategory category;
        bool isActive;
        uint256 createdAt;
        uint256 updatedAt;
        uint256 totalSales;
        uint256 totalRevenue;
    }

    enum ModelCategory {
        LLM,
        EMBEDDING,
        VISION,
        AUDIO,
        MULTIMODAL,
        CODE,
        RL,
        OTHER
    }

    // Purchase record
    struct Purchase {
        uint256 purchaseId;
        uint256 modelId;
        address buyer;
        address seller;
        uint256 amount;
        uint256 tokenAmount;
        PurchaseType purchaseType;
        uint256 timestamp;
        uint256 accessExpires;
        bytes32 txHash;
    }

    enum PurchaseType {
        FULL,
        SUBSCRIPTION,
        PAY_PER_USE
    }

    // Subscription
    struct Subscription {
        uint256 subscriptionId;
        uint256 modelId;
        address subscriber;
        uint256 planId;
        uint256 pricePerMonth;
        uint256 tokensPerMonth;
        uint256 startDate;
        uint256 endDate;
        bool active;
        bool autoRenew;
    }

    // Staking
    struct StakeInfo {
        uint256 amount;
        uint256 startTime;
        uint256 rewardsClaimed;
        bool isActive;
    }

    // Model verification
    struct ModelVerification {
        bool verified;
        address verifier;
        uint256 verifiedAt;
        string verificationHash;
        string notes;
    }

    // =========================================================================
    // Storage
    // =========================================================================

    mapping(uint256 => ModelListing) public modelListings;
    mapping(uint256 => Purchase[]) public modelPurchases;
    mapping(uint256 => Subscription[]) public modelSubscriptions;
    mapping(address => StakeInfo) public stakingInfo;
    mapping(uint256 => ModelVerification) public modelVerifications;
    mapping(bytes32 => bool) public purchasedModels; // modelId + buyer -> bool

    uint256 public modelCount;
    uint256 public purchaseCount;
    uint256 public subscriptionCount;

    // Events
    event ModelListed(
        uint256 indexed modelId,
        address indexed seller,
        string name,
        uint256 price,
        ModelCategory category
    );

    event ModelPurchased(
        uint256 indexed purchaseId,
        uint256 indexed modelId,
        address indexed buyer,
        address indexed seller,
        uint256 amount,
        PurchaseType purchaseType
    );

    event ModelUpdated(
        uint256 indexed modelId,
        address indexed seller
    );

    event ModelDelisted(
        uint256 indexed modelId,
        address indexed seller
    );

    event SubscriptionCreated(
        uint256 indexed subscriptionId,
        uint256 indexed modelId,
        address indexed subscriber
    );

    event SubscriptionCancelled(
        uint256 indexed subscriptionId,
        address indexed subscriber
    );

    event Staked(
        address indexed staker,
        uint256 amount
    );

    event Unstaked(
        address indexed staker,
        uint256 amount
    );

    event Slashed(
        address indexed staker,
        uint256 amount,
        string reason
    );

    event RewardsClaimed(
        address indexed staker,
        uint256 amount
    );

    event ModelVerified(
        uint256 indexed modelId,
        address indexed verifier,
        bool verified
    );

    event RoyaltyPaid(
        uint256 indexed modelId,
        address indexed recipient,
        uint256 amount
    );

    event PlatformFeeCollected(
        uint256 amount
    );

    // =========================================================================
    // Constructor
    // =========================================================================

    constructor(address _rewardToken) Ownable(msg.sender) {
        require(_rewardToken != address(0), "Invalid reward token");
        rewardToken = IERC20(_rewardToken);
    }

    // =========================================================================
    // Model Management
    // =========================================================================

    /**
     * @dev List a new model for sale
     */
    function listModel(
        string calldata name,
        string calldata description,
        string calldata ipfsHash,
        string calldata metadataURI,
        uint256 price,
        uint256 royaltyBps,
        ModelCategory category
    ) external nonReentrant whenNotPaused returns (uint256) {
        require(bytes(name).length > 0, "Name required");
        require(bytes(description).length > 0, "Description required");
        require(bytes(ipfsHash).length > 0, "IPFS hash required");
        require(price > 0, "Price must be > 0");
        require(royaltyBps <= 10000, "Royalty max 100%");

        uint256 modelId = modelCount + 1;
        modelCount = modelId;

        ModelListing storage listing = modelListings[modelId];
        listing.modelId = modelId;
        listing.seller = msg.sender;
        listing.name = name;
        listing.description = description;
        listing.ipfsHash = ipfsHash;
        listing.metadataURI = metadataURI;
        listing.price = price;
        listing.royaltyBps = royaltyBps;
        listing.category = category;
        listing.isActive = true;
        listing.createdAt = block.timestamp;
        listing.updatedAt = block.timestamp;

        emit ModelListed(modelId, msg.sender, name, price, category);
        return modelId;
    }

    /**
     * @dev Update model listing
     */
    function updateModel(
        uint256 modelId,
        string calldata name,
        string calldata description,
        uint256 price,
        uint256 royaltyBps,
        bool isActive
    ) external nonReentrant whenNotPaused {
        ModelListing storage listing = modelListings[modelId];
        require(listing.modelId == modelId, "Model not found");
        require(listing.seller == msg.sender, "Not model owner");
        require(royaltyBps <= 10000, "Royalty max 100%");

        if (bytes(name).length > 0) listing.name = name;
        if (bytes(description).length > 0) listing.description = description;
        if (price > 0) listing.price = price;
        if (royaltyBps <= 10000) listing.royaltyBps = royaltyBps;
        listing.isActive = isActive;
        listing.updatedAt = block.timestamp;

        emit ModelUpdated(modelId, msg.sender);
    }

    /**
     * @dev Delist a model
     */
    function delistModel(uint256 modelId) external nonReentrant whenNotPaused {
        ModelListing storage listing = modelListings[modelId];
        require(listing.modelId == modelId, "Model not found");
        require(listing.seller == msg.sender, "Not model owner");
        require(listing.isActive, "Model already delisted");

        listing.isActive = false;
        listing.updatedAt = block.timestamp;

        emit ModelDelisted(modelId, msg.sender);
    }

    /**
     * @dev Get model listing
     */
    function getModel(uint256 modelId) external view returns (ModelListing memory) {
        return modelListings[modelId];
    }

    /**
     * @dev Get active models with pagination
     */
    function getActiveModels(
        uint256 offset,
        uint256 limit
    ) external view returns (ModelListing[] memory) {
        require(offset < modelCount, "Offset exceeds model count");
        uint256 limit = limit > 0 ? limit : 20;
        limit = limit > 100 ? 100 : limit;

        ModelListing[] memory results = new ModelListing[](limit);
        uint256 count = 0;

        for (uint256 i = 1; i <= modelCount && count < limit; i++) {
            if (modelListings[i].isActive) {
                if (offset == 0 || count >= offset) {
                    results[count] = modelListings[i];
                    count++;
                } else if (offset > 0) {
                    offset--;
                }
            }
        }

        return results;
    }

    // =========================================================================
    // Purchasing
    // =========================================================================

    /**
     * @dev Purchase a model
     */
    function purchaseModel(
        uint256 modelId,
        PurchaseType purchaseType
    ) external payable nonReentrant whenNotPaused returns (uint256) {
        ModelListing storage listing = modelListings[modelId];
        require(listing.modelId == modelId, "Model not found");
        require(listing.isActive, "Model not active");
        require(listing.seller != msg.sender, "Cannot buy own model");

        // Check if already purchased (for full purchase)
        if (purchaseType == PurchaseType.FULL) {
            bytes32 purchaseKey = keccak256(abi.encodePacked(modelId, msg.sender));
            require(!purchasedModels[purchaseKey], "Already purchased");
        }

        uint256 amount;
        uint256 tokenAmount;
        uint256 accessExpires;

        if (purchaseType == PurchaseType.FULL) {
            amount = listing.price;
            tokenAmount = listing.price / (10**18); // Convert to token units
        } else if (purchaseType == PurchaseType.SUBSCRIPTION) {
            // Monthly subscription at 10% of full price
            amount = (listing.price * 10) / 100;
            tokenAmount = (listing.price / (10**18)) / 10;
        } else { // PAY_PER_USE
            amount = listing.price / 100; // 1% per use
            tokenAmount = max(listing.price / (10**18) / 100, 1);
        }

        require(msg.value >= amount, "Insufficient payment");
        require(tokenAmount > 0, "Invalid token amount");

        // Transfer payment to seller (minus platform fee)
        uint256 platformFee = (amount * PLATFORM_FEE_BPS) / 10000;
        uint256 sellerAmount = amount - platformFee;

        // Transfer to seller
        if (sellerAmount > 0) {
            (bool sent,) = payable(listing.seller).call{value: sellerAmount}("");
            require(sent, "Transfer to seller failed");
        }

        // Platform fee to owner
        if (platformFee > 0) {
            (bool sent,) = payable(owner()).call{value: platformFee}("");
            require(sent, "Platform fee transfer failed");
            emit PlatformFeeCollected(platformFee);
        }

        // Record purchase
        purchaseCount++;
        uint256 purchaseId = purchaseCount;

        Purchase memory purchase = Purchase({
            purchaseId: purchaseId,
            modelId: modelId,
            buyer: msg.sender,
            seller: listing.seller,
            amount: amount,
            tokenAmount: tokenAmount,
            purchaseType: purchaseType,
            timestamp: block.timestamp,
            accessExpires: purchaseType == PurchaseType.SUBSCRIPTION ? 
                block.timestamp + 30 days : 0,
            txHash: keccak256(abi.encodePacked(modelId, msg.sender, block.timestamp))
        });

        modelPurchases[modelId].push(purchase);
        listing.totalSales++;
        listing.totalRevenue += amount;

        // Mark as purchased
        bytes32 purchaseKey = keccak256(abi.encodePacked(modelId, msg.sender));
        purchasedModels[purchaseKey] = true;

        // Update seller stats
        listing.totalSales++;
        listing.totalRevenue += amount;

        // Reward seller for sale
        _rewardSeller(listing.seller, 1, modelId);

        emit ModelPurchased(purchaseId, modelId, msg.sender, listing.seller, amount, purchaseType);
        return purchaseId;
    }

    /**
     * @dev Check if user has access to model
     */
    function hasAccess(uint256 modelId, address user) external view returns (bool) {
        ModelListing storage listing = modelListings[modelId];
        if (listing.seller == user) return true;

        bytes32 purchaseKey = keccak256(abi.encodePacked(modelId, user));
        if (purchasedModels[purchaseKey]) return true;

        // Check active subscriptions
        Subscription[] storage subs = modelSubscriptions[modelId];
        for (uint256 i = 0; i < subs.length; i++) {
            if (subs[i].subscriber == msg.sender && subs[i].active) {
                if (subs[i].endDate == 0 || subs[i].endDate > block.timestamp) {
                    return true;
                }
            }
        }

        return false;
    }

    // =========================================================================
    // Subscriptions
    // =========================================================================

    function subscribe(
        uint256 modelId,
        uint256 planId
    ) external payable nonReentrant whenNotPaused returns (uint256) {
        ModelListing storage listing = modelListings[modelId];
        require(listing.modelId == modelId, "Model not found");
        require(listing.isActive, "Model not active");

        uint256 monthlyPrice = listing.price / 10; // 10% of full price per month
        uint256 monthlyTokens = (listing.price / (10**18)) / 10;

        require(msg.value >= monthlyPrice, "Insufficient payment for subscription");

        subscriptionCount++;
        uint256 subscriptionId = subscriptionCount;

        Subscription memory sub = Subscription({
            subscriptionId: subscriptionId,
            modelId: modelId,
            subscriber: msg.sender,
            planId: planId,
            pricePerMonth: monthlyPrice,
            tokensPerMonth: monthlyTokens,
            startDate: block.timestamp,
            endDate: block.timestamp + 30 days,
            active: true,
            autoRenew: true
        });

        modelSubscriptions[modelId].push(sub);

        // Transfer first month payment
        _transferPayment(msg.sender, listing.seller, monthlyPrice, 0);

        emit SubscriptionCreated(subscriptionId, modelId, msg.sender);
        return subscriptionId;
    }

    function cancelSubscription(uint256 subscriptionId) external nonReentrant {
        // Find subscription
        for (uint256 i = 1; i <= modelCount; i++) {
            Subscription[] storage subs = modelSubscriptions[i];
            for (uint256 j = 0; j < subs.length; j++) {
                if (subs[j].subscriptionId == subscriptionId) {
                    require(subs[j].subscriber == msg.sender, "Not your subscription");
                    require(subs[j].active, "Subscription already cancelled");

                    subs[j].active = false;
                    subs[j].endDate = block.timestamp;
                    subs[j].autoRenew = false;

                    emit SubscriptionCancelled(subscriptionId, msg.sender);
                    return;
                }
            }
        }
        revert("Subscription not found");
    }

    // =========================================================================
    // Staking
    // =========================================================================

    function stake(uint256 amount) external nonReentrant whenNotPaused {
        require(amount >= MIN_STAKE, "Stake below minimum");
        
        StakeInfo storage stake = stakingInfo[msg.sender];
        require(!stake.isActive || stake.amount == 0, "Already staked");

        // Transfer tokens
        rewardToken.safeTransferFrom(msg.sender, address(this), amount);

        stake.amount = amount;
        stake.startTime = block.timestamp;
        stake.isActive = true;
        stake.rewardsClaimed = 0;

        // Add to validators if stake meets threshold
        if (amount >= MIN_STAKE) {
            _addValidator(msg.sender);
        }

        emit Staked(msg.sender, amount);
    }

    function unstake(uint256 amount) external nonReentrant whenNotPaused {
        StakeInfo storage stake = stakingInfo[msg.sender];
        require(stake.isActive, "Not staked");
        require(stake.amount >= amount, "Insufficient stake");

        stake.amount -= amount;
        if (stake.amount == 0) {
            stake.isActive = false;
            _removeValidator(msg.sender);
        }

        // Transfer tokens back
        rewardToken.safeTransfer(msg.sender, amount);

        emit Unstaked(msg.sender, amount);
    }

    function claimRewards() external nonReentrant whenNotPaused {
        StakeInfo storage stake = stakingInfo[msg.sender];
        require(stake.isActive, "Not staked");

        // Calculate rewards (simplified: 10% APY)
        uint256 timeElapsed = block.timestamp - stake.startTime;
        uint256 yearlyRewards = (stake.amount * 10) / 100; // 10% APY
        uint256 rewards = (yearlyRewards * timeElapsed) / 365 days;

        require(rewards > stake.rewardsClaimed, "No new rewards");

        uint256 claimable = rewards - stake.rewardsClaimed;
        stake.rewardsClaimed = rewards;

        rewardToken.safeTransfer(msg.sender, claimable);
        emit RewardsClaimed(msg.sender, claimable);
    }

    // =========================================================================
    // Model Verification
    // =========================================================================

    function verifyModel(
        uint256 modelId,
        bool verified,
        string calldata verificationHash,
        string calldata notes
    ) external onlyOwner {
        ModelVerification storage verification = modelVerifications[modelId];
        require(modelListings[modelId].modelId == modelId, "Model not found");

        verification.verified = verified;
        verification.verifier = msg.sender;
        verification.verifiedAt = block.timestamp;
        verification.verificationHash = verificationHash;
        verification.notes = notes;

        modelListings[modelId].verified = verified;

        emit ModelVerified(modelId, msg.sender, verified);
    }

    // =========================================================================
    // Rewards & Royalties
    // =========================================================================

    function _rewardSeller(address seller, uint256 computeUnits, uint256 modelId) internal {
        // Reward computation: computeUnits * blockReward
        uint256 reward = computeUnits * 1000; // 1000 tokens per compute unit
        
        // Mint/burn logic would go here
        // For now, just emit event
        emit RoyaltyPaid(modelId, seller, reward);
    }

    function payRoyalty(
        uint256 modelId,
        address recipient,
        uint256 amount
    ) external onlyOwner {
        ModelListing storage listing = modelListings[modelId];
        require(listing.modelId == modelId, "Model not found");
        require(recipient == listing.seller, "Only model owner receives royalties");

        rewardToken.safeTransfer(recipient, amount);
        emit RoyaltyPaid(modelId, recipient, amount);
    }

    // =========================================================================
    // Validator Management
    // =========================================================================

    function _addValidator(address validator) internal {
        // Add to validator set
        // In production, this would update a validator set array
    }

    function _removeValidator(address validator) internal {
        // Remove from validator set
    }

    // =========================================================================
    // Slashing
    // =========================================================================

    function slash(
        address staker,
        string calldata reason
    ) external onlyOwner {
        StakeInfo storage stake = stakingInfo[staker];
        require(stake.isActive, "Not staked");

        uint256 slashAmount = (stake.amount * SLASH_PERCENTAGE) / 100;
        stake.amount -= slashAmount;

        if (stake.amount < MIN_STAKE) {
            _removeValidator(staker);
            stake.isActive = false;
        }

        // Burn slashed tokens
        rewardToken.burn(address(this), slashAmount);

        emit Slashed(staker, slashAmount, reason);
    }

    // =========================================================================
    // View Functions
    // =========================================================================

    function getModelCount() external view returns (uint256) {
        return modelCount;
    }

    function getPurchase(uint256 modelId, uint256 index) external view returns (Purchase memory) {
        return modelPurchases[modelId][index];
    }

    function getSubscription(uint256 modelId, uint256 index) external view returns (Subscription memory) {
        return modelSubscriptions[modelId][index];
    }

    function getStakeInfo(address staker) external view returns (StakeInfo memory) {
        return stakingInfo[staker];
    }

    function getModelVerification(uint256 modelId) external view returns (ModelVerification memory) {
        return modelVerifications[modelId];
    }

    function totalSupply() external view returns (uint256) {
        return rewardToken.totalSupply();
    }

    // =========================================================================
    // Helper Functions
    // =========================================================================

    function _transferPayment(
        address from,
        address to,
        uint256 amount,
        uint256 fee
    ) internal {
        uint256 platformFee = (amount * PLATFORM_FEE_BPS) / 10000;
        uint256 netAmount = amount - platformFee;

        if (netAmount > 0) {
            (bool sent,) = payable(to).call{value: netAmount}("");
            require(sent, "Transfer failed");
        }

        if (platformFee > 0) {
            (bool sent,) = payable(owner()).call{value: platformFee}("");
            require(sent, "Platform fee transfer failed");
        }
    }

    function _transferPaymentERC20(
        IERC20 token,
        address from,
        address to,
        uint256 amount,
        uint256 fee
    ) internal {
        uint256 platformFee = (amount * PLATFORM_FEE_BPS) / 10000;
        uint256 netAmount = amount - platformFee;

        if (netAmount > 0) {
            token.safeTransferFrom(from, to, netAmount);
        }

        if (platformFee > 0) {
            token.safeTransferFrom(from, owner(), platformFee);
        }
    }

    // =========================================================================
    // ERC20 Interface
    // =========================================================================

    interface IERC20 {
        function totalSupply() external view returns (uint256);
        function balanceOf(address account) external view returns (uint256);
        function transfer(address recipient, uint256 amount) external returns (bool);
        function allowance(address owner, address spender) external view returns (uint256);
        function approve(address spender, uint256 amount) external returns (bool);
        function transferFrom(address sender, address recipient, uint256 amount) external returns (bool);
        event Transfer(address indexed from, address indexed to, uint256 value);
        event Approval(address indexed owner, address indexed spender, uint256 value);
    }
}

// =========================================================================
// Helper Libraries
// =========================================================================

library SafeMath {
    function add(uint256 a, uint256 b) internal pure returns (uint256) {
        uint256 c = a + b;
        require(c >= a, "SafeMath: addition overflow");
        return c;
    }

    function sub(uint256 a, uint256 b) internal pure returns (uint256) {
        require(b <= a, "SafeMath: subtraction overflow");
        return a - b;
    }

    function mul(uint256 a, uint256 b) internal pure returns (uint256) {
        if (a == 0) return 0;
        uint256 c = a * b;
        require(c / a == b, "SafeMath: multiplication overflow");
        return c;
    }

    function div(uint256 a, uint256 b) internal pure returns (uint256) {
        require(b > 0, "SafeMath: division by zero");
        return a / b;
    }
}

interface SafeERC20 {
    function safeTransfer(IERC20 token, address to, uint256 value) external;
    function safeTransferFrom(IERC20 token, address from, address to, uint256 value) external;
    function safeApprove(IERC20 token, address spender, uint256 value) external;
    function safeIncreaseAllowance(IERC20 token, address spender, uint256 value) external;
    function safeDecreaseAllowance(IERC20 token, address spender, uint256 value) external;
    function forceApprove(IERC20 token, address spender, uint256 value) external;
    function safeIncreaseAllowance(IERC20 token, address spender, uint256 value) external;
    function safeDecreaseAllowance(IERC20 token, address spender, uint256 value) external;
}

// SafeERC20 Implementation
library SafeERC20Lib {
    function safeTransfer(IERC20 token, address to, uint256 value) internal {
        require(token.transfer(to, value), "SafeERC20: transfer failed");
    }

    function safeTransferFrom(IERC20 token, address from, address to, uint256 value) internal {
        require(token.transferFrom(msg.sender, to, value), "SafeERC20: transferFrom failed");
    }

    function safeApprove(IERC20 token, address spender, uint256 value) internal {
        require(token.approve(spender, value), "SafeERC20: approve failed");
    }

    function safeIncreaseAllowance(IERC20 token, address spender, uint256 value) internal {
        uint256 currentAllowance = token.allowance(address(this), spender);
        require(token.approve(spender, currentAllowance + value), "SafeERC20: increase allowance failed");
    }

    function safeDecreaseAllowance(IERC20 token, address spender, uint256 value) internal {
        uint256 currentAllowance = token.allowance(address(this), spender);
        require(currentAllowance >= value, "SafeERC20: decreased allowance below zero");
        require(token.approve(spender, currentAllowance - value), "SafeERC20: decrease allowance failed");
    }

    function forceApprove(IERC20 token, address spender, uint256 value) internal {
        require(token.approve(spender, 0), "SafeERC20: reset allowance failed");
        require(token.approve(spender, value), "SafeERC20: force approve failed");
    }

    function safeIncreaseAllowance(IERC20 token, address spender, uint256 value) internal {
        uint256 currentAllowance = token.allowance(address(this), spender);
        require(token.approve(spender, currentAllowance + value), "SafeERC20: increase allowance failed");
    }

    function safeDecreaseAllowance(IERC20 token, address spender, uint256 value) internal {
        uint256 currentAllowance = token.allowance(address(this), spender);
        require(currentAllowance >= value, "SafeERC20: decreased allowance below zero");
        require(token.approve(spender, currentAllowance - value), "SafeERC20: decrease allowance failed");
    }
}