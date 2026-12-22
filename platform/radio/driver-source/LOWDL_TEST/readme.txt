	- 进入代码目录
	- make可以编译，make clean清除编译结果
	- 运行	./main (无参数，以射频默认设置运行)
	  sudo ./main txgain 40 （发射衰减 0~40， 当衰减值设为0时，发射功率最大）
	  sudo ./main rxgain 5  （接收增益 0~30， 当衰减值设为30时，接收功率最大）
      sudo ./main -c 3349380000 （频点设置）
      sudo ./main allon 射频持续发送信号，用于频谱仪功率测试
	  sudo ./main txgain 40 rxgain 5 -c 3349380000 （同时设置发射衰减，接收增益，频点）

	- 程序运行后，会输出射频工作的发射衰减，接收增益，频点等信息：
	   freq=3349380000,3349380000; tx_att=40,40,40,40; rxGain=5,5,5,5; 

	- 环回测试：
	  运行：sudo ./main txgain 20 rxgain 10 -c 3349380000 （同时设置发射衰减，接收增益，频点）
	  输出：每秒输出接收数据相关峰值位置：（maxI为定值，大概在15~20时表明工作正常）
	    maxI 17, maxV 304821496
        maxI 17, maxV 310891475
        maxI 17, maxV 308044854


    输出功率测试
       运行 sudo ./main txgain 10 rxgain 10 -c 3349380000 allon   （此时射频输出功率为3dB左右）