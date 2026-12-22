1，安装ubuntu 22.04.4 LTS版本；
	- BIOS 启动intel-vt(IOmmu)或AMD-V
	- 使用U盘安装22.04.4LTS；制作启动盘时，设置GPT（NOT MBR）、DD（NOT ISO）；
	- 设置IP
	- 连接wifi；
	- 换源（可选）
	- 禁用自动更新

2，ssh安装：
	- sudo apt update
	- sudo apt install openssh-server
	- sudo systemctl start ssh
	- sudo systemctl enable ssh
	#在另一台机器上验证，可连接；
	- 命令行输入：“ssh pc51@192.168.199.51”能响应；
	- 使用vsc连接；可能需要删除 用户名/.ssh/hosts文件；

3，cpoy文件到ubuntu：
	- 在win电脑上，打开命令行，使用scp命令，将本地文件copy到远程；		
	- scp C:\work\dpdk\MLNX_OFED_LINUX-24.10-3.2.5.0-ubuntu22.04-x86_64.tgz pc51@192.168.199.51:/home/pc51/szr
	- scp C:\work\dpdk\dpdk-20.11.10.tar.xz pc51@192.168.199.51:/home/pc51/szr
	- scp C:\work\dpdk\repo_0225.bundle pc51@192.168.199.51:/home/pc51/szr
	或者：
	- scp -r C:\work\dpdk\repo pc51@192.168.199.51:/home/pc51/szr

4，软件安装（在win电脑，使用vsc远程）：
	- sudo apt install git -y
	- sudo apt install net-tools -y
	- sudo apt install build-essential -y
	- sudo apt install python3-pip -y
	- sudo apt install python3-pyelftools libnuma-dev libpcap0.8-dev pkg-config	-y // dpdk 依赖
	- sudo pip3 install meson ninja	//dpdk依赖

5，安装MLNX_OFED:
	- 此文件为100g网卡MCX455A专用；10g网卡无需此软件；
	- 软件下载地址：https://network.nvidia.com/products/infiniband-drivers/linux/mlnx_ofed/
	- ssh到szr目录；
	- 解压：tar -xf MLNX_OFED_LINUX-24.10-3.2.5.0-ubuntu22.04-x86_64.tgz
	- 进入解压后目录
	- 安装：sudo	./mlnxofedinstall

6，修改grub，大页内存；
	- 在/etc/default/grub中添加修改以下内容
	GRUB_CMDLINE_LINUX="default_hugepagesz=1GB hugepagesz=1G hugepages=20 iommu=pt intel_iommu=on"
	- (使用"sudo vi /etc/default/grub"打开grub，将光标移动到前半个引号上；鼠标右键即可粘贴；然后“:wq”保存退出；)
	- 输入命令："sudo update-grub" 
	- 重启电脑。

7，安装dpdk：
	- 进入szr目录：
	- #解压：	tar -xJf dpdk-20.11.10.tar.xz		
	- 进入解压完毕的DPDK源码根目录
	- meson build
	- cd build
	- ninja
	- sudo ninja install
	- sudo ldconfig

8，代码预备：
	使用10g网卡： 
	- sudo modprobe vfio-pci
	- sudo dpdk-devbind.py -b vfio-pci 01:00.0 01:00.1 
	使用100g网卡（设置MTU，关闭自动协商）：
	- sudo ifconfig enp1s0f0np0 mtu 9000
	- sudo ethtool -s enp1s0f0np0 speed 100000 autoneg off
	- 查询：sudo ethtool enp1s0f0np0 |grep -E "Speed|Link detected|Auto-negotiation"
	使用100g网卡，配置40g模式，运行：
	- sudo ethtool -s enp1s0f0np0 speed 40000 autoneg off

9，执行代码：
	- 进入szr目录
	- cd src
	- 编译代码：make
	- 运行： sudo ./main

10，备份代码：
	- git bundle create repo.bundle HEAD --all
	- git clone repo.bundle repo

11，每次重启后需要执行（以下均为运行时配置，重启/驱动重载后失效）：
	网卡链路：100G 网卡必须"强制 40G + 关自动协商"，否则对端不握手、无链路；
		- 一键脚本（含 MTU 9000 + 强制40G）： sudo ./nic40g.sh
		- 等价手工命令：
			sudo ifconfig enp1s0f0np0 mtu 9000
			sudo ethtool -s enp1s0f0np0 speed 40000 autoneg off
		- 验证： ethtool enp1s0f0np0 | grep -E "Speed|Link detected"
		  期望 Speed: 40000Mb/s、Link detected: yes（刚执行完偶发 no，等板卡握手即可）
	1GB 大页：main 启动前 free_hugepages 必须 >=1，否则 EAL 报 Cannot get hugepage information；
		- 查看： cat /sys/kernel/mm/hugepages/hugepages-1048576kB/free_hugepages
		- 为0时补足： sudo sysctl -w vm.nr_hugepages=8
		（本机 user.slice 有约4个1GB页的隐形占用，默认 nr=4 时 free 常为0）
	运行 main（网卡保持 mlx5_core 内核驱动，勿绑 vfio-pci）：
		- cd <仓库>/linux_drv
		- sudo ./main
		- 正常标志：几秒内出现 dpdklib: log rx ... 持续刷、以及 ctrl_recv: temp=...（板卡回的控制帧）
		- 退出：按 Ctrl-C（已支持优雅退出，会释放大页）；不要用 kill -9 / timeout -k
		- 偶发一条 rx SN error 属板卡重新同步，正常现象


