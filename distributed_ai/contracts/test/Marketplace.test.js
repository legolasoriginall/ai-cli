/**
 * Test suite for ModelMarketplace smart contract
 * 
 * Run with: npx hardhat test
 */

const { expect } = require("chai");
const { ethers, upgrades } = require("hardhat");
const { loadFixture } = require("@nomicfoundation/hardhat-network-helpers");

describe("ModelMarketplace", function () {
  // Fixture for deploying contracts
  async function deployMarketplaceFixture() {
    const [owner, seller, buyer, verifier, other] = await ethers.getSigners();

    // Deploy mock ERC20 token
    const MockERC20 = await ethers.getContractFactory("MockERC20");
    const rewardToken = await MockERC20.deploy("AI Reward Token", "AIRT", ethers.utils.parseEther("100000000"));
    await rewardToken.deployed();

    // Deploy ModelMarketplace
    const ModelMarketplace = await ethers.getContractFactory("ModelMarketplace");
    const marketplace = await ModelMarketplace.deploy(rewardToken.address);
    await marketplace.deployed();

    // Mint tokens to seller and buyer for testing
    await rewardToken.mint(seller.address, ethers.utils.parseEther("10000"));
    await rewardToken.mint(buyer.address, ethers.utils.parseEther("10000"));
    await rewardToken.mint(verifier.address, ethers.utils.parseEther("1000"));

    return { marketplace, rewardToken, owner, seller, buyer, verifier, other };
  }

  describe("Deployment", function () {
    it("Should deploy with correct reward token", async function () {
      const { marketplace, rewardToken } = await loadFixture(deployMarketplaceFixture);
      expect(await marketplace.rewardToken()).to.equal(rewardToken.address);
    });

    it("Should set owner correctly", async function () {
      const { marketplace, owner } = await loadFixture(deployMarketplaceFixture);
      expect(await marketplace.owner()).to.equal(owner.address);
    });

    it("Should have correct constants", async function () {
      const { marketplace } = await loadFixture(deployMarketplaceFixture);
      expect(await marketplace.PLATFORM_FEE_BPS()).to.equal(250);
      expect(await marketplace.ROYALTY_BPS()).to.equal(500);
      expect(await marketplace.MIN_STAKE()).to.equal(ethers.utils.parseEther("10000"));
    });
  });

  describe("Model Listing", function () {
    it("Should list a new model", async function () {
      const { marketplace, seller } = await loadFixture(deployMarketplaceFixture);

      const tx = await marketplace.connect(seller).listModel(
        "Test Model",
        "A test model for testing",
        "QmTestHash123",
        "ipfs://QmMetadata123",
        ethers.utils.parseEther("100"),
        500, // 5% royalty
        0 // LLM category
      );

      const receipt = await tx.wait();
      const event = receipt.events.find(e => e.event === "ModelListed");
      expect(event).to.not.be.undefined;
      expect(event.args.modelId).to.equal(1);
      expect(event.args.seller).to.equal(seller.address);
      expect(event.args.price).to.equal(ethers.utils.parseEther("100"));

      const model = await marketplace.getModel(1);
      expect(model.name).to.equal("Test Model");
      expect(model.seller).to.equal(seller.address);
      expect(model.price).to.equal(ethers.utils.parseEther("100"));
      expect(model.isActive).to.be.true;
    });

    it("Should reject listing with zero price", async function () {
      const { marketplace, seller } = await loadFixture(deployMarketplaceFixture);

      await expect(
        marketplace.connect(seller).listModel(
          "Free Model",
          "Free model",
          "QmHash",
          "ipfs://meta",
          0,
          500,
          0
        )
      ).to.be.revertedWith("Price must be > 0");
    });

    it("Should reject excessive royalty", async function () {
      const { marketplace, seller } = await loadFixture(deployMarketplaceFixture);

      await expect(
        marketplace.connect(seller).listModel(
          "High Royalty Model",
          "High royalty",
          "QmHash",
          "ipfs://meta",
          ethers.utils.parseEther("100"),
          15000, // 150% - too high
          0
        )
      ).to.be.revertedWith("Royalty max 100%");
    });

    it("Should allow seller to update model", async function () {
      const { marketplace, seller } = await loadFixture(deployMarketplaceFixture);

      await marketplace.connect(seller).listModel(
        "Original Model",
        "Original description",
        "QmHash123",
        "ipfs://meta123",
        ethers.utils.parseEther("100"),
        500,
        0
      );

      await marketplace.connect(seller).updateModel(
        1,
        "Updated Model",
        "Updated description",
        ethers.utils.parseEther("150"),
        600,
        true
      );

      const model = await marketplace.getModel(1);
      expect(model.name).to.equal("Updated Model");
      expect(model.description).to.equal("Updated description");
      expect(model.price).to.equal(ethers.utils.parseEther("150"));
      expect(model.royaltyBps).to.equal(600);
      expect(model.isActive).to.be.true;
    });

    it("Should prevent non-owner from updating", async function () {
      const { marketplace, seller, buyer } = await loadFixture(deployMarketplaceFixture);

      await marketplace.connect(seller).listModel(
        "Test Model",
        "Description",
        "QmHash",
        "ipfs://meta",
        ethers.utils.parseEther("100"),
        500,
        0
      );

      await expect(
        marketplace.connect(buyer).updateModel(1, "Hacked", "Hacked", 0, 0, false)
      ).to.be.revertedWith("Not model owner");
    });

    it("Should allow seller to delist model", async function () {
      const { marketplace, seller } = await loadFixture(deployMarketplaceFixture);

      await marketplace.connect(seller).listModel(
        "Model to Delete",
        "Description",
        "QmHash",
        "ipfs://meta",
        ethers.utils.parseEther("100"),
        500,
        0
      );

      await marketplace.connect(seller).delistModel(1);

      const model = await marketplace.getModel(1);
      expect(model.isActive).to.be.false;
    });

    it("Should prevent non-owner from delisting", async function () {
      const { marketplace, seller, buyer } = await loadFixture(deployMarketplaceFixture);

      await marketplace.connect(seller).listModel(
        "Test Model",
        "Description",
        "QmHash",
        "ipfs://meta",
        ethers.utils.parseEther("100"),
        500,
        0
      );

      await expect(
        marketplace.connect(buyer).delistModel(1)
      ).to.be.revertedWith("Not model owner");
    });
  });

  describe("Model Purchasing", function () {
    it("Should allow buying a model", async function () {
      const { marketplace, seller, buyer, rewardToken } = await loadFixture(deployMarketplaceFixture);

      await marketplace.connect(seller).listModel(
        "Test Model",
        "Description",
        "QmHash123",
        "ipfs://meta",
        ethers.utils.parseEther("100"),
        500,
        0
      );

      const initialBuyerBalance = await ethers.provider.getBalance(buyer.address);
      const initialSellerBalance = await ethers.provider.getBalance(seller.address);

      const price = ethers.utils.parseEther("100");
      const tx = await marketplace.connect(buyer).purchaseModel(1, 0, { value: price }); // FULL purchase
      const receipt = await tx.wait();

      const event = receipt.events.find(e => e.event === "ModelPurchased");
      expect(event).to.not.be.undefined;
      expect(event.args.modelId).to.equal(1);
      expect(event.args.buyer).to.equal(buyer.address);
      expect(event.args.seller).to.equal(seller.address);
      expect(event.args.amount).to.equal(ethers.utils.parseEther("100"));

      // Check model stats updated
      const model = await marketplace.getModel(1);
      expect(model.totalSales).to.equal(1);
      expect(model.totalRevenue).to.equal(ethers.utils.parseEther("100"));
    });

    it("Should reject purchase of inactive model", async function () {
      const { marketplace, seller, buyer } = await loadFixture(deployMarketplaceFixture);

      await marketplace.connect(seller).listModel(
        "Inactive Model",
        "Description",
        "QmHash",
        "ipfs://meta",
        ethers.utils.parseEther("100"),
        500,
        0
      );

      await marketplace.connect(seller).delistModel(1);

      await expect(
        marketplace.connect(buyer).purchaseModel(1, 0, { value: ethers.utils.parseEther("100") })
      ).to.be.revertedWith("Model not active");
    });

    it("Should prevent buying own model", async function () {
      const { marketplace, seller } = await loadFixture(deployMarketplaceFixture);

      await marketplace.connect(seller).listModel(
        "Own Model",
        "Description",
        "QmHash",
        "ipfs://meta",
        ethers.utils.parseEther("100"),
        500,
        0
      );

      await expect(
        marketplace.connect(seller).purchaseModel(1, 0, { value: ethers.utils.parseEther("100") })
      ).to.be.revertedWith("Cannot buy own model");
    });

    it("Should prevent duplicate full purchase", async function () {
      const { marketplace, seller, buyer } = await loadFixture(deployMarketplaceFixture);

      await marketplace.connect(seller).listModel(
        "Test Model",
        "Description",
        "QmHash",
        "ipfs://meta",
        ethers.utils.parseEther("100"),
        500,
        0
      );

      await marketplace.connect(buyer).purchaseModel(1, 0, { value: ethers.utils.parseEther("100") });

      await expect(
        marketplace.connect(buyer).purchaseModel(1, 0, { value: ethers.utils.parseEther("100") })
      ).to.be.revertedWith("Already purchased");
    });
  });

  describe("Subscriptions", function () {
    it("Should allow subscribing to a model", async function () {
      const { marketplace, seller, buyer } = await loadFixture(deployMarketplaceFixture);

      await marketplace.connect(seller).listModel(
        "Subscription Model",
        "Description",
        "QmHash",
        "ipfs://meta",
        ethers.utils.parseEther("1000"),
        500,
        0
      );

      const monthlyPrice = ethers.utils.parseEther("100"); // 10% of 1000
      const tx = await marketplace.connect(buyer).subscribe(1, 1, { value: ethers.utils.parseEther("100") });
      const receipt = await tx.wait();

      const event = receipt.events.find(e => e.event === "SubscriptionCreated");
      expect(event).to.not.be.undefined;
      expect(event.args.subscriptionId).to.equal(1);
      expect(event.args.subscriber).to.equal(buyer.address);

      const subs = await marketplace.modelSubscriptions(1, 0);
      expect(subs.subscriber).to.equal(buyer.address);
      expect(subs.active).to.be.true;
      expect(subs.endDate).to.equal(Math.floor(Date.now() / 1000) + 30 * 24 * 60 * 60);
    });

    it("Should allow cancelling subscription", async function () {
      const { marketplace, seller, buyer } = await loadFixture(deployMarketplaceFixture);

      await marketplace.connect(seller).listModel(
        "Sub Model",
        "Desc",
        "QmHash",
        "ipfs://meta",
        ethers.utils.parseEther("1000"),
        500,
        0
      );

      await marketplace.connect(buyer).subscribe(1, 1, { value: ethers.utils.parseEther("100") });

      await marketplace.connect(buyer).cancelSubscription(1);

      const sub = await marketplace.modelSubscriptions(1, 0);
      expect(sub.active).to.be.false;
      expect(sub.endDate).to.be.gt(0);
    });
  });

  describe("Staking", function () {
    it("Should allow staking tokens", async function () {
      const { marketplace, seller, rewardToken } = await loadFixture(deployMarketplaceFixture);

      await rewardToken.mint(seller.address, ethers.utils.parseEther("20000"));
      await rewardToken.connect(seller).approve(marketplace.address, ethers.utils.parseEther("20000"));

      await marketplace.connect(seller).stake(ethers.utils.parseEther("15000"));

      const stakeInfo = await marketplace.getStakeInfo(seller.address);
      expect(stakeInfo.amount).to.equal(ethers.utils.parseEther("15000"));
      expect(stakeInfo.isActive).to.be.true;
    });

    it("Should reject stake below minimum", async function () {
      const { marketplace, seller, rewardToken } = await loadFixture(deployMarketplaceFixture);

      await rewardToken.mint(seller.address, ethers.utils.parseEther("5000"));
      await rewardToken.connect(seller).approve(marketplace.address, ethers.utils.parseEther("5000"));

      await expect(
        marketplace.connect(seller).stake(ethers.utils.parseEther("5000"))
      ).to.be.revertedWith("Stake below minimum");
    });

    it("Should allow unstaking", async function () {
      const { marketplace, seller, rewardToken } = await loadFixture(deployMarketplaceFixture);

      await rewardToken.mint(seller.address, ethers.utils.parseEther("20000"));
      await rewardToken.connect(seller).approve(marketplace.address, ethers.utils.parseEther("20000"));
      await marketplace.connect(seller).stake(ethers.utils.parseEther("15000"));

      await marketplace.connect(seller).unstake(ethers.utils.parseEther("5000"));

      const stakeInfo = await marketplace.getStakeInfo(seller.address);
      expect(stakeInfo.amount).to.equal(ethers.utils.parseEther("10000"));
    });
  });

  describe("Model Verification", function () {
    it("Should allow owner to verify model", async function () {
      const { marketplace, owner, seller } = await loadFixture(deployMarketplaceFixture);

      await marketplace.connect(seller).listModel(
        "Verifiable Model",
        "Desc",
        "QmHash",
        "ipfs://meta",
        ethers.utils.parseEther("100"),
        500,
        0
      );

      await marketplace.connect(owner).verifyModel(
        1,
        true,
        "QmVerificationHash123",
        "Verified by team"
      );

      const model = await marketplace.getModel(1);
      expect(model.verified).to.be.true;

      const verification = await marketplace.getModelVerification(1);
      expect(verification.verified).to.be.true;
      expect(verification.verifier).to.equal(owner.address);
      expect(verification.verificationHash).to.equal("QmVerificationHash123");
    });

    it("Should prevent non-owner from verifying", async function () {
      const { marketplace, seller, buyer } = await loadFixture(deployMarketplaceFixture);

      await marketplace.connect(seller).listModel(
        "Test Model",
        "Desc",
        "QmHash",
        "ipfs://meta",
        ethers.utils.parseEther("100"),
        500,
        0
      );

      await expect(
        marketplace.connect(buyer).verifyModel(1, true, "hash", "note")
      ).to.be.revertedWith("Ownable: caller is not the owner");
    });
  });

  describe("Slashing", function () {
    it("Should allow owner to slash stake", async function () {
      const { marketplace, owner, seller, rewardToken } = await loadFixture(deployMarketplaceFixture);

      await rewardToken.mint(seller.address, ethers.utils.parseEther("20000"));
      await rewardToken.connect(seller).approve(marketplace.address, ethers.utils.parseEther("20000"));
      await marketplace.connect(seller).stake(ethers.utils.parseEther("15000"));

      await marketplace.connect(owner).slash(seller.address, "Malicious behavior");

      const stakeInfo = await marketplace.getStakeInfo(seller.address);
      expect(stakeInfo.amount).to.equal(ethers.utils.parseEther("13500")); // 10% slashed
    });
  });

  describe("Pausing", function () {
    it("Should pause and unpause contract", async function () {
      const { marketplace, owner } = await loadFixture(deployMarketplaceFixture);

      await marketplace.connect(owner).pause();
      expect(await marketplace.paused()).to.be.true;

      await marketplace.connect(owner).unpause();
      expect(await marketplace.paused()).to.be.false;
    });

    it("Should prevent operations when paused", async function () {
      const { marketplace, owner, seller } = await loadFixture(deployMarketplaceFixture);

      await marketplace.connect(owner).pause();

      await expect(
        marketplace.connect(seller).listModel(
          "Paused Model",
          "Desc",
          "QmHash",
          "ipfs://meta",
          ethers.utils.parseEther("100"),
          500,
          0
        )
      ).to.be.revertedWith("Pausable: paused");
    });
  });

  describe("Access Control", function () {
    it("Should prevent non-owner from pausing", async function () {
      const { marketplace, seller } = await loadFixture(deployMarketplaceFixture);

      await expect(marketplace.connect(seller).pause()).to.be.revertedWith("Ownable: caller is not the owner");
    });

    it("Should prevent non-owner from verifying", async function () {
      const { marketplace, seller, buyer } = await loadFixture(deployMarketplaceFixture);

      await marketplace.connect(seller).listModel(
        "Test Model",
        "Desc",
        "QmHash",
        "ipfs://meta",
        ethers.utils.parseEther("100"),
        500,
        0
      );

      await expect(
        marketplace.connect(buyer).verifyModel(1, true, "hash", "note")
      ).to.be.revertedWith("Ownable: caller is not the owner");
    });
  });

  describe("Edge Cases", function () {
    it("Should handle zero address model ID gracefully", async function () {
      const { marketplace } = await loadFixture(deployMarketplaceFixture);

      const model = await marketplace.getModel(0);
      expect(model.modelId).to.equal(0);
      expect(model.isActive).to.be.false;
    });

    it("Should return empty for non-existent model", async function () {
      const { marketplace } = await loadFixture(deployMarketplaceFixture);

      const model = await marketplace.getModel(999);
      expect(model.modelId).to.equal(0);
    });
  });
});