	- 进入代码目录
	- make可以编译，make clean清除编译结果
	- 运行	./main (无参数，以射频默认设置运行)
	  sudo ./main txgain 40 （发射衰减 0~40， 当衰减值设为0时，发射功率最大）
	  sudo ./main rxgain 5  （接收增益 0~30， 当衰减值设为30时，接收功率最大）
      sudo ./main -c 3349380000 （频点设置）
      
	  定位： sudo ./main period 100 capAnts 4 
	  如果 output_flag.txt 为大于0的数，每次变化，抓一次数据（半分钟，30个包，一个包大小245k）