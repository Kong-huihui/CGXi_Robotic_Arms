#define GL_GLEXT_PROTOTYPES
#include <GL/glcorearb.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <cstdlib>
#include <cstdio>
#include <cmath>
#include <vector>
#include <cassert>
#include <iostream>
#include <fstream>
using namespace std;
const char* vs=R"(#version 450
layout(location=0)in vec3 p;
layout(location=1)in vec3 norm;
layout(location=2)in vec3 col;
layout(location=3)in vec3 aux;
uniform mat4 frames[16];
uniform vec4 comp;
uniform float freeZ;
uniform int cam;
out vec3 albedo,normal,world,localP;
flat out int id;
void main(){
 int k=int(aux.x);
 vec3 pt=p,n=norm;
 if(k==12){
  pt.z+=aux.z*freeZ;
  if(aux.y>0.5){
   bool head=aux.y<1.5;
   float travel=head?.028:.015;
   float weight=clamp((abs(pt.y)-(head?.027:.032))/travel,0,1);
   vec2 delta=head?comp.xy:comp.zw;
   float s=pt.y<0?delta.x:-delta.y;
   pt.y+=s*weight;
   if(weight>0.0 && weight<1.0)n.y/=max(.01,1.-abs(s)/travel);
  }
 }
 vec4 w=frames[k]*vec4(pt,1);
 albedo=col; normal=mat3(frames[k])*n; world=w.xyz;localP=p;id=k;
 vec3 c=(frames[14+cam]*w).xyz;
 float z=-c.z;
 gl_Position=vec4(c.x*(426./448.),-c.y*(426./264.),z*1.00080032-.0160064,z);
})";
const char* fs=R"(#version 450
in vec3 albedo,normal,world,localP;
flat in int id;
uniform mat4 frames[16];
uniform vec3 eye;
out vec4 frag;
float noise(vec3 p) {
 p=fract(p*.1031);
 p+=dot(p,p.yzx+33.33);
 return fract((p.x+p.y)*p.z);
}
void main(){
 vec3 n=normalize(normal),v=normalize(eye-world);
 if(dot(n,v)<0.) n=-n;
 vec3 key=normalize(vec3(-.55,.42,1.0)),fill=normalize(vec3(.57,-.50,.60));
 float lit=.32+.35*max(0.,dot(n,key))+.19*max(0.,dot(n,fill))+.10*n.z;
 vec3 tint=vec3(1.01,1,.98);
 float spec=.075*pow(max(0.,dot(n,normalize(v+key))),35.)+.031*pow(max(0.,dot(n,normalize(v+fill))),15.);
 vec3 center=frames[12][3].xyz;
 vec3 color=albedo;
 float occ=1.;
 if(id==12){
   float grain=noise(floor(localP*1550.));
   lit=(.66+.32*max(0.,dot(n,key))+.15*max(0.,dot(n,fill)))*(.91+grain*.14);
   lit+=.09*pow(1.-abs(dot(v,n)),3.);
   if(color.r>.97 && color.g<.7)color=vec3(1.08,.393,.009);
   spec=.004;
   occ*=.59+.41*smoothstep(.8,.836,world.z);
   for(int j=10;j<=11;j++){
     vec3 diff=world-frames[j][3].xyz;
     occ*=1.-.4*exp(-280.*dot(diff,diff));
   }
 }else if(id==13 && abs(world.z-.8)<.035){
   float h=max(0.,center.z-.847);
   vec3 loc=transpose(mat3(frames[12]))*vec3(world.xy-center.xy+vec2(-.28,.22)*h,0.);
   vec2 uv=loc.xy/(vec2(.075,.047)+h*.44);
   occ*=1.-.72*exp(-dot(uv,uv)-h*4.);
   for(int j=5;j<9;j++){
     vec3 a=frames[j][3].xyz;
     vec2 d=(world.xy-a.xy+vec2(-.15,.11)*(a.z-.8));
     occ*=1.-.16*exp(-dot(d,d)*29.);
   }
   if(world.z<.799)occ*=.7;
   if(world.z>.798 && color.r>.60)lit+=.03*(noise(floor(localP*900.))-.5);
 }else if(id<12){
   float d=length(world-center);
   occ*=1.-.32*exp(-94.*d*d);
   lit*=.92;
 }
 if(id==12) {lit*=.88;spec*=.3;}else if(id!=13 || color.r<.8){lit*=.76;spec*=.76;}
 vec3 rgb=(color*lit+spec)*tint*occ;
 frag=vec4(pow(max(vec3(0),rgb),vec3(.454545)),1.);
})";
const char* vv=R"(#version 450
void main(){
 vec2 p=vec2(float(gl_VertexID&1),float(gl_VertexID>>1));
 gl_Position=vec4(p*4.-1.,0.,1.);
})";
const char* ff=R"(#version 450
uniform sampler2D scene;
uniform sampler2D rays;
uniform sampler2D depthTex;
float rangeAt(vec2 p){return .0080032/(1.00040016-texture(depthTex,p).x);}
float occlusion(vec2 p){
 float z=rangeAt(p);
 if(z>1.59)return 1.;float acc=0.;
 for(int i=0;i<12;i++){
    float t=float(i)*2.39996;
    float radius=(.003+.003*float(i));
    vec2 off=vec2(cos(t),sin(t))*(radius/z)*vec2(213./448.,213./528.);
    vec2 q=p+off;
    if(floor(p.y*2.)!=floor(q.y*2.))continue;
    float delta=z-rangeAt(q);
    acc+=smoothstep(.14,1.2,delta/radius)*(1.-smoothstep(.012,.085,delta));
 }
 return 1.-min(.42,.052*acc*(1.-smoothstep(1.2,1.59,z)));
}
uniform vec2 pixel;
out vec4 frag;
void main(){
 ivec2 i=ivec2(gl_FragCoord.xy);
 vec2 p=texelFetch(rays,ivec2(i.x,i.y%240),0).xy;
 p.y=(p.y+float(i.y/240))*.5;
 vec2 d=pixel*.48;
 vec3 v=texture(scene,p-d).rgb+texture(scene,p+d).rgb+texture(scene,p+vec2(-d.x,d.y)).rgb+texture(scene,p+vec2(d.x,-d.y)).rgb;
 frag=vec4(v*.25*occlusion(p),1.);
})";
GLuint program(const char* v,const char* f){
 GLuint p=glCreateProgram();char msg[3000];int ok;
 for(int i=0;i<2;i++){
  GLuint s=glCreateShader(i?GL_FRAGMENT_SHADER:GL_VERTEX_SHADER);auto src=i?f:v;
  glShaderSource(s,1,&src,nullptr);glCompileShader(s);glGetShaderiv(s,GL_COMPILE_STATUS,&ok);
  if(!ok){glGetShaderInfoLog(s,3000,nullptr,msg);cerr<<msg;exit(2);}
  glAttachShader(p,s);
 }
 glLinkProgram(p);glGetProgramiv(p,GL_LINK_STATUS,&ok);
 if(!ok){glGetProgramInfoLog(p,3000,nullptr,msg);cerr<<msg;exit(2);}
 return p;
}
GLuint tex(int w,int h,int type=GL_RGBA8){
 GLuint t;glGenTextures(1,&t);glBindTexture(GL_TEXTURE_2D,t);glTexStorage2D(GL_TEXTURE_2D,1,type,w,h);
 glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_LINEAR);glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_LINEAR);
 glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_S,GL_CLAMP_TO_EDGE);glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_T,GL_CLAMP_TO_EDGE);return t;
}
GLuint fb(int w,int h,GLuint t){
 GLuint a,d;glGenFramebuffers(1,&a);glBindFramebuffer(GL_FRAMEBUFFER,a);glFramebufferTexture2D(GL_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,t,0);
 glGenRenderbuffers(1,&d);glBindRenderbuffer(GL_RENDERBUFFER,d);glRenderbufferStorage(GL_RENDERBUFFER,GL_DEPTH_COMPONENT24,w,h);
 glFramebufferRenderbuffer(GL_FRAMEBUFFER,GL_DEPTH_ATTACHMENT,GL_RENDERBUFFER,d);assert(glCheckFramebufferStatus(GL_FRAMEBUFFER)==GL_FRAMEBUFFER_COMPLETE);return a;
}
int main(int argc,char**argv){
 auto query=(PFNEGLQUERYDEVICESEXTPROC)eglGetProcAddress("eglQueryDevicesEXT");
 EGLDeviceEXT devs[8]; EGLint count=0;query(8,devs,&count);
 auto platform=(PFNEGLGETPLATFORMDISPLAYEXTPROC)eglGetProcAddress("eglGetPlatformDisplayEXT");
 EGLDisplay disp=platform(EGL_PLATFORM_DEVICE_EXT,devs[0],nullptr);
 assert(eglInitialize(disp,nullptr,nullptr));eglBindAPI(EGL_OPENGL_API);
 EGLint spec[]={EGL_SURFACE_TYPE,EGL_PBUFFER_BIT,EGL_RENDERABLE_TYPE,EGL_OPENGL_BIT,EGL_NONE};
 EGLConfig config;eglChooseConfig(disp,spec,&config,1,&count);assert(count);
 EGLContext ctx=eglCreateContext(disp,config,EGL_NO_CONTEXT,nullptr);
 assert(eglMakeCurrent(disp,EGL_NO_SURFACE,EGL_NO_SURFACE,ctx));
 cerr<<glGetString(GL_RENDERER)<<endl;
 GLuint prog=program(vs,fs),post=program(vv,ff),vao,b[2];
 glGenVertexArrays(1,&vao);glBindVertexArray(vao);glGenBuffers(2,b);
 ifstream geom(argv[1],ios::binary);int nv,ni;geom.read((char*)&nv,4);geom.read((char*)&ni,4);
 vector<float> points(12*nv);vector<int> indices(ni);
 geom.read((char*)points.data(),nv*48);geom.read((char*)indices.data(),ni*4);assert(geom);
 glBindBuffer(GL_ARRAY_BUFFER,b[0]);glBufferData(GL_ARRAY_BUFFER,nv*48,points.data(),GL_STATIC_DRAW);
 glBindBuffer(GL_ELEMENT_ARRAY_BUFFER,b[1]);glBufferData(GL_ELEMENT_ARRAY_BUFFER,ni*4,indices.data(),GL_STATIC_DRAW);
 for(int i=0;i<4;i++){glEnableVertexAttribArray(i);glVertexAttribPointer(i,3,GL_FLOAT,GL_FALSE,48,(void*)(intptr_t)(12*i));}
 int w=896,h=528;GLuint t=tex(w,2*h),big=fb(w,2*h,t),small=fb(424,480,tex(424,480));
 glBindFramebuffer(GL_FRAMEBUFFER,big);
 glActiveTexture(GL_TEXTURE2);GLuint depth=tex(w,2*h,GL_DEPTH_COMPONENT24);
 glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_NEAREST);glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_NEAREST);
 glFramebufferTexture2D(GL_FRAMEBUFFER,GL_DEPTH_ATTACHMENT,GL_TEXTURE_2D,depth,0);
 glUseProgram(post);glUniform1i(glGetUniformLocation(post,"depthTex"),2);
 vector<float> rays(424*240*2);ifstream map("rays.bin",ios::binary);map.read((char*)rays.data(),rays.size()*4);assert(map);
 glActiveTexture(GL_TEXTURE1);tex(424,240,GL_RG32F);glTexSubImage2D(GL_TEXTURE_2D,0,0,0,424,240,GL_RG,GL_FLOAT,rays.data());
 glActiveTexture(GL_TEXTURE0);glBindTexture(GL_TEXTURE_2D,t);
 glUseProgram(post);glUniform1i(glGetUniformLocation(post,"rays"),1);glUniform2f(glGetUniformLocation(post,"pixel"),1.f/w,.5f/h);
 vector<unsigned char> out(424*480*4);
 float d[267];int f=0;
 while(fread(d,4,267,stdin)==267){
  glBindFramebuffer(GL_FRAMEBUFFER,big);glEnable(GL_DEPTH_TEST);glClearColor(.392,.45,.50,1);glClear(GL_COLOR_BUFFER_BIT|GL_DEPTH_BUFFER_BIT);glUseProgram(prog);
  glUniformMatrix4fv(glGetUniformLocation(prog,"frames"),16,GL_TRUE,d);
  glUniform4fv(glGetUniformLocation(prog,"comp"),1,d+256);glUniform1f(glGetUniformLocation(prog,"freeZ"),d[260]);
  for(int i=0;i<2;i++){
    glViewport(0,h*i,w,h);glUniform1i(glGetUniformLocation(prog,"cam"),i);glUniform3fv(glGetUniformLocation(prog,"eye"),1,d+261+i*3);
    glDrawElements(GL_TRIANGLES,ni,GL_UNSIGNED_INT,nullptr);
  }
  glDisable(GL_DEPTH_TEST);glBindFramebuffer(GL_FRAMEBUFFER,small);glViewport(0,0,424,480);glUseProgram(post);glDrawArrays(GL_TRIANGLES,0,3);
  glReadPixels(0,0,424,480,GL_RGBA,GL_UNSIGNED_BYTE,out.data());
  assert(glGetError()==GL_NO_ERROR);
  if(fwrite(out.data(),1,out.size(),stdout)!=out.size())return 3;
  f++;
 }
 cerr<<"FRAMES "<<f<<endl;
}
