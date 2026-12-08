/**
 * Deployment script for ModelMarketplace smart contract
 * 
 * Usage:
 *   npx hardhat run contracts/deploy.js --network <network>
 * 
 * Networks:
 * - localhost: Local Hardhat network
 * - sepolia: Sepolia testnet
 * - mainnet: Ethereum mainnet
 * - polygon: Polygon mainnet
 * - arbitrum: Arbitrum One
 * - optimism: Optimism
 */

const hre = require("hardhat");
const fs = require("fs");
const path = require("path");

async function main() {
    console.log("Deploying ModelMarketplace contract...");

    // Get deployer account
    const [deployer] = await hre.ethers.getSigners();
    console.log("Deploying with account:", deployer.address);
    console.log("Account balance:", (await deployer.getBalance()).toString());

    // Get reward token address (use mock token for local testing)
    let rewardTokenAddress;
    
    if (hre.network.name === "localhost" || hre.network.name === "hardhat") {
        // Deploy mock ERC20 token for local testing
        const MockERC20 = await hre.ethers.getContractFactory("MockERC20");
        const mockToken = await MockERC20.deploy("AI Reward Token", "AIRT", hre.ethers.utils.parseEther("100000000"));
        await mockToken.deployed();
        rewardTokenAddress = mockToken.address;
        console.log("Mock reward token deployed at:", rewardTokenAddress);
        
        // Mint some tokens to deployer for testing
        await mockToken.mint(deployer.address, hre.ethers.utils.parseEther("1000000"));
    } else {
        // Use existing token on testnet/mainnet
        // These would be configured per network
        const networkConfigs = {
            sepolia: "0x...", // Sepolia testnet reward token
            mainnet: "0x...", // Mainnet reward token
            polygon: "0x...", // Polygon reward token
            arbitrum: "0x...", // Arbitrum reward token
            optimism: "0x...", // Optimism reward token
        };
        
        rewardTokenAddress = networkConfigs[hre.network.name];
        if (!rewardTokenAddress) {
            throw new Error(`No reward token configured for network: ${hre.network.name}`);
        }
        console.log("Using reward token:", rewardTokenAddress);
    }

    // Deploy ModelMarketplace
    console.log("Deploying ModelMarketplace...");
    const ModelMarketplace = await hre.ethers.getContractFactory("ModelMarketplace");
    const marketplace = await ModelMarketplace.deploy(rewardTokenAddress);
    await marketplace.deployed();
    
    console.log("ModelMarketplace deployed to:", marketplace.address);
    console.log("Transaction hash:", marketplace.deployTransaction.hash);

    // Verify contract on Etherscan (if not local)
    if (hre.network.name !== "localhost" && hre.network.name !== "hardhat") {
        console.log("Waiting for block confirmations...");
        await marketplace.deployTransaction.wait(5);
        
        console.log("Verifying contract on Etherscan...");
        try {
            await hre.run("verify:verify", {
                address: marketplace.address,
                constructorArguments: [rewardTokenAddress],
            });
            console.log("Contract verified on Etherscan");
        } catch (error) {
            console.log("Verification failed:", error.message);
        }
    }

    // Save deployment info
    const deploymentInfo = {
        network: hre.network.name,
        chainId: hre.network.config.chainId,
        contractAddress: marketplace.address,
        rewardToken: rewardTokenAddress,
        deployer: deployer.address,
        deployTransaction: marketplace.deployTransaction.hash,
        blockNumber: await hre.ethers.provider.getBlockNumber(),
        timestamp: new Date().toISOString(),
        abi: ModelMarketplace.interface.format("json")
    };

    // Save deployment info
    const deploymentsDir = path.join(__dirname, "..", "deployments");
    if (!fs.existsSync(deploymentsDir)) {
        fs.mkdirSync(deploymentsDir, { recursive: true });
    }
    
    const deploymentFile = path.join(deploymentsDir, `${hre.network.name}-${Date.now()}.json`);
    fs.writeFileSync(deploymentFile, JSON.stringify(deploymentInfo, null, 2));
    console.log("Deployment info saved to:", deploymentFile);

    // Save to latest deployment file
    const latestFile = path.join(deploymentsDir, `${hre.network.name}-latest.json`);
    fs.writeFileSync(latestFile, JSON.stringify(deploymentInfo, null, 2));
    console.log("Latest deployment info saved to:", latestFile);

    console.log("\n=== Deployment Summary ===");
    console.log("Contract: ModelMarketplace");
    console.log("Address:", marketplace.address);
    console.log("Reward Token:", rewardTokenAddress);
    console.log("Network:", hre.network.name);
    console.log("==============================\n");

    return {
        marketplace: marketplace.address,
        rewardToken: rewardTokenAddress,
        deployer: deployer.address
    };
}

// Handle errors
main()
    .then(() => process.exit(0))
    .catch((error) => {
        console.error("Deployment failed:", error);
        process.exit(1);
    });