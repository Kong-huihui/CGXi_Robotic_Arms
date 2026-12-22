"""Read the generated ROS image-reader timing using the gNB's installed Fast DDS, without opening a transport."""
import base64,json,os,shlex,sys,tempfile
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'overrides/src'),str(HERE.parents[1])]
from so101_edge.ros_bridge import bind_dds
from remote_ops import run

cpp=r'''#include <fastrtps/xmlparser/XMLProfileManager.h>
#include <fastrtps/attributes/SubscriberAttributes.h>
#include <iostream>
int main(int argc,char **argv) {
    using namespace eprosima::fastrtps;
    using namespace eprosima::fastrtps::xmlparser;
    if(argc!=2 || XMLProfileManager::loadXMLFile(argv[1])!=XMLP_ret::XML_OK) return 1;
    SubscriberAttributes image;
    if(XMLProfileManager::fillSubscriberAttributes("/so101/observation",image)!=XMLP_ret::XML_OK) return 2;
    std::cout << image.times.heartbeatResponseDelay.nanosec << std::endl;
    return image.times.heartbeatResponseDelay.seconds==0 && image.times.heartbeatResponseDelay.nanosec==80000000 ? 0 : 3;
}'''
def main():
    with tempfile.TemporaryDirectory() as d:
        work=Path(d)
        with patch.dict(os.environ,{'SO101_IMAGE_FEEDBACK_MS':'80'}),patch('subprocess.check_output',side_effect=[
                b'[{"addr_info":[{"family":"inet","local":"10.45.0.1"}]}]',b'[{"dev":"ogstun"}]']):
            bind_dds('ogstun','10.45.0.44',work,'default','tcp','gnb')
        xml=(work/'fastdds.xml').read_bytes()
    verify="""from pathlib import Path
import base64,subprocess,tempfile,json
r=Path('/home/yuzhuo/ros2-py312/install')
with tempfile.TemporaryDirectory() as temp:
 d=Path(temp);(d/'check.cpp').write_bytes(base64.b64decode(CPP));(d/'fastdds.xml').write_bytes(base64.b64decode(XML))
 cmd=['c++','-std=c++17','-I'+str(r/'fastrtps/include'),'-I'+str(r/'fastcdr/include'),str(d/'check.cpp'),'-L'+str(r/'fastrtps/lib'),'-lfastrtps','-o',str(d/'check')]
 subprocess.run(cmd,check=True);out=subprocess.check_output([d/'check',d/'fastdds.xml'],text=True)
 print(json.dumps(dict(reader='/so101/observation',effective_nanoseconds=int(out.strip()),dds='2.6.11',network_opened=False)))
""".replace('CPP',repr(base64.b64encode(cpp.encode()).decode())).replace('XML',repr(base64.b64encode(xml).decode()))
    command='source /home/yuzhuo/ros2-py312/install/setup.bash && taskset -c 20 python3 -c '+shlex.quote(verify)
    result=run('gnb',command,45)
    if result.get('exit')!=0:raise RuntimeError(result.get('stderr','')[-2200:])
    readback=json.loads(result['stdout'].splitlines()[-1]);assert readback['effective_nanoseconds']==80000000
    (HERE/'dds-reader-test.json').write_text(json.dumps(readback,indent=2)+'\n',newline='\n');print(readback)
if __name__=='__main__':main()
