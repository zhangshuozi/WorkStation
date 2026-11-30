#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <ctype.h>
#include "foo.c"
static int numbers(char *p,char *end,int *out) {
    int n=0;
    while(p<end) {
        if(isdigit((unsigned char)*p)) out[n++]=(int)strtol(p,&p,10);
        else ++p;
    }
    return n;
}
int main(void) {
    size_t n=0, cap=4096;
    char *line=malloc(cap);
    int ch;
    while((ch=getchar())!=EOF) {
        if(n+1==cap) { cap*=2; line=realloc(line,cap); }
        line[n++]=(char)ch;
    }
    line[n]=0;
    char *first=strchr(line,'"'), *last=strrchr(line,'"');
    *last=0;
    printf("%d\n",longestStable(first+1,atoi(strchr(last+1,',')+1)));
    free(line);
    return 0;
}
